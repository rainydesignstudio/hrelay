"""Codex App Server adapter. Handles only explicitly named local test threads."""
import json
import os
import queue
import subprocess
import threading
import uuid
from pathlib import Path
from relay_core import VERSION, wire,valid,require,RelayError
from hrelay import cx_path


class CodexHost:
    def __init__(self, folder, titles, on_tool, event):
        self.folder=Path(folder).resolve(strict=True)
        self.project=None
        self.titles=set(titles)
        self.on_tool=on_tool
        self.event=event
        self.ids={}
        self.pending={}
        self.lock=threading.Lock()
        env={k:v for k,v in os.environ.items() if k in
             ('PATH','HOME','LANG','TMPDIR','CODEX_HOME','USER','LOGNAME','LC_ALL','SHELL')}
        self.proc=subprocess.Popen([cx_path(),'app-server','--listen','stdio://'],cwd=self.folder,
            env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        self.reader=threading.Thread(target=self._read,daemon=True)
        self.reader.start()
        try:
            self.rpc('initialize',clientInfo=dict(name='hrelay',version=VERSION),
                     capabilities=dict(experimentalApi=True))
            self._send({'method':'initialized','params':{}})
            # Desktop sidebar IDs may be different from this App Server's project IDs.
            self.project = self.local_project()
        except Exception:
            self.close()
            raise

    def local_project(self):
        ids=[]
        cursor=None
        while True:
            page=self.rpc('project/list',limit=100,cursor=cursor)
            for row in page['data']:
                if [r.get('path') for r in row.get('roots',[])]==[str(self.folder)]:
                    ids.append(row['id'])
            cursor=page.get('nextCursor')
            if not cursor:break
        require(len(ids)==1,'missing or ambiguous local project')
        return ids[0]

    def _send(self,msg):
        with self.lock:
            self.proc.stdin.write(wire(msg))
            self.proc.stdin.flush()

    def _tool(self,row):
        p=row['params']
        ok=False
        value='denied'
        try:
            uid=p['threadId']
            require(self.matches(uid) and p['tool']=='hrelay_probe' and p['callId'] and p['turnId'],
                    'unauthorized call')
            value=self.on_tool(uid,p)
            ok=True
        except Exception as e:
            self.event('denied',type(e).__name__)
        self._send(dict(id=row['id'],result=dict(success=ok,
            contentItems=[dict(type='inputText',text=json.dumps(value,ensure_ascii=False))])))

    def _read(self):
        for line in self.proc.stdout:
            row=json.loads(line)
            if 'method' in row:
                if 'id' in row:
                    if row['method']=='item/tool/call':
                        threading.Thread(target=self._tool,args=(row,),daemon=True).start()
                    else:
                        self._send(dict(id=row['id'],error=dict(code=-32601,message='not permitted')))
                else:
                    p=row.get('params',{})
                    if p.get('threadId') in self.ids:
                        self.event(row['method'],p)
                continue
            result=self.pending.get(row.get('id'))
            if result: result.put_nowait(row)

    def rpc(self,method,**params):
        rid=uuid.uuid4().hex
        out=self.pending[rid]=queue.Queue(1)
        try:
            self._send(dict(method=method,id=rid,params=params))
            data=out.get(timeout=25)
            if 'error' in data:
                self.event('rpcError',{'method':method,'error':data['error']})
                raise RelayError('Codex rejected '+method)
            return data['result']
        finally:self.pending.pop(rid,None)

    def find(self,title,*,active_only=False):
        require(title in self.titles,'not a test title')
        rows=[]
        for archived in ((False,) if active_only else (False,True)):
            cursor=None
            while True:
                result=self.rpc('thread/list',searchTerm=title,cwd=str(self.folder),
                                limit=50,cursor=cursor,archived=archived)
                rows.extend(t for t in result['data'] if t.get('name')==title)
                cursor=result.get('nextCursor')
                if not cursor:break
        return rows

    def check(self,row):
        return (row.get('projectId')==self.project and
                Path(row.get('cwd','')).resolve()==self.folder and row.get('ephemeral') is False)

    def read(self,uid):
        require(uid in self.ids,'unknown thread')
        data=self.rpc('thread/read',threadId=uid,includeTurns=False)['thread']
        require(data['id']==uid and self.check(data),'project mismatch')
        return data

    def matches(self,uid):
        return uid in self.ids and self.read(uid).get('name')==self.ids[uid]

    def attach(self,uid,title,*,resume=False):
        """Use the approved ID only. A title match never authorizes creation or a move."""
        require(valid(uid) and self.local_project()==self.project,'project changed')
        rows=self.find(title,active_only=True)
        require(len(rows)==1 and rows[0]['id']==uid and self.check(rows[0]),'wrong existing thread')
        row=self.rpc('thread/read',threadId=uid,includeTurns=False)['thread']
        require(row['id']==uid and row.get('name')==title and self.check(row),'thread changed')
        state=row.get('status',{}).get('type')
        if resume and state=='notLoaded':
            row=self.rpc('thread/resume',threadId=uid,excludeTurns=True)['thread']
            require(row['id']==uid and row.get('name')==title and self.check(row),'resume mismatch')
            state=row.get('status',{}).get('type')
        require(state=='idle' or (not resume and state=='notLoaded'),'thread unavailable')
        self.ids[uid]=title
        return state

    def create(self,title,dry,workspace):
        require(self.project==self.local_project(),'project changed')
        if self.find(title):return dict(state='conflict')
        if dry:return dict(state='ready')
        tool=dict(type='function',name='hrelay_probe',description='Perform the single explicitly requested hrelay fixture step. Use the supplied code verbatim. No file operations.',
            inputSchema={'type':'object','properties':{'code':{'type':'string'}},'required':['code'],'additionalProperties':False})
        row=self.rpc('thread/start',cwd=str(self.folder),projectId=self.project,
                     ephemeral=False,sandbox='read-only',approvalPolicy='on-request',dynamicTools=[tool])['thread']
        uid=row['id']
        require(valid(uid),'unusable thread ID')
        self.ids[uid]=title
        self.event('created',{'id':uid,'matched':self.check(row)})
        try:
            require(self.check(row),'wrong project')
            self.rpc('thread/name/set',threadId=uid,name=title)
            if self.matches(uid):return dict(state='verified',id=uid,workspace=workspace,title=title)
        except Exception:pass
        return dict(state='created',id=uid)

    def turn(self,uid,text):
        require(self.matches(uid),'thread changed')
        turn=self.rpc('turn/start',threadId=uid,cwd=str(self.folder),
                      input=[dict(type='text',text=text)])['turn']
        return turn['id']

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=20)
        self.reader.join(timeout=2)
        self.proc.stdout.close()
