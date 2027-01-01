"""A single stdio worker shared by host callbacks. Only the parent holds host APIs."""
import json
from contextlib import closing
import links
import modes
import os
from pathlib import Path
import queue
import socket
import subprocess
import sys
import threading
import time
import uuid
from mcp_context import HostCall,label
from relay_core import VERSION, require,wire,RelayError,MID


class Bridge:
    """Trusted parent. current() must re-check the native principal and live grant."""
    def __init__(self, workspace, home, *, native_actions=True):
        self.workspace=label(workspace)
        self.native_actions=native_actions
        home=Path(home)
        require(home.is_absolute() and home.is_dir() and home.resolve()==home
                and home.stat().st_uid==os.getuid() and not home.stat().st_mode & 0o077,
                'private local data directory required')
        self.store=home/'.local/share/harness-relay'
        self.pending={}
        self.ready={}
        self.lock=threading.Lock()
        self.writer=threading.Lock()
        self.disconnected=False
        self.sock,child=socket.socketpair()
        server=Path(__file__).with_name('hrelay_mcp.py')
        self.actions,cmd=socket.socketpair()
        with child,cmd:
            flags=['--action-fd',str(cmd.fileno())] if native_actions else []
            fds=(child.fileno(),cmd.fileno()) if native_actions else (child.fileno(),)
            self.proc=subprocess.Popen([sys.executable,'-IB',str(server),
                '--context-fd',str(child.fileno()),'--workspace',workspace,*flags],
                env={'HOME':str(home),'PATH':'/usr/bin:/bin'},pass_fds=fds,
                stdout=subprocess.PIPE,stdin=subprocess.PIPE)
        self.proc.stdin.write(wire(dict(jsonrpc='2.0',id='start',method='initialize',
            params=dict(protocolVersion='2025-11-25',capabilities={},clientInfo={'name':'hrelay-host','version':VERSION}))))
        self.proc.stdin.flush()
        greeting=json.loads(self.proc.stdout.readline())
        require(greeting.get('result',{}).get('serverInfo',{}).get('version')==VERSION,'wrong worker')
        self.proc.stdin.write(wire(dict(jsonrpc='2.0',method='notifications/initialized')))
        self.proc.stdin.flush()
        loops=[self._control,self._read]
        if native_actions:
            loops.append(lambda:self._control(True))
        self.workers=[threading.Thread(target=f,daemon=True) for f in loops]
        for t in self.workers:t.start()

    def call(self,current,name,args,expires,*,create_grant=None,action=None):
        rid=uuid.uuid4().hex
        ctx=current()
        require(ctx and ctx.workspace==self.workspace and expires>time.time(),'invalid caller')
        mid=None
        if name=='create_session':
            require(self.native_actions and action,'no approved creation adapter')
        if name in ('send','reply') and not args.get('dry_run'):
            if self.native_actions:
                require(action, 'missing native transport')
            # The host retains a transport ID even if stdio dies before the response.
            mid=args['id'] if 'id' in args else uuid.uuid4().hex[:24]
            require(isinstance(mid,str) and MID.fullmatch(mid),'invalid message id')
            args=dict(args,id=mid)
        bound=HostCall(rid,name,args,ctx,int(expires),create_grant=create_grant)
        output=queue.Queue(1)
        msg=wire(dict(jsonrpc='2.0',method='tools/call',id=rid,params=dict(name=name,arguments=args)))
        try:
            with self.writer:
                with self.lock:
                    if self.disconnected or self.proc.poll() is not None:
                        raise RelayError('worker unavailable before submission',
                                         code='WORKER_DISCONNECTED',mid=mid)
                    self.pending[rid]=(bound,current,action,output)
                try:
                    self.proc.stdin.write(msg)
                    self.proc.stdin.flush()
                except (OSError,ValueError):
                    self._disconnect()
            try:
                res=output.get(timeout=65)
            except queue.Empty:
                res=None
            if not res or 'result' not in res:
                if mid:
                    raise RelayError('worker interrupted; check original id, do not retry',
                                     code='DELIVERY_UNCERTAIN',mid=mid)
                raise RelayError('unconfirmed worker request',code='WORKER_DISCONNECTED')
            payload=res['result']
            data=json.loads(payload['content'][0]['text'])
            if payload['isError'] and 'state' not in data:
                if mid and data.get('id')==mid:
                    raise RelayError('not confirmed; check original id, do not retry',
                                     code='DELIVERY_UNCERTAIN',mid=mid)
                raise RelayError(data.get('error','operation rejected'),mid=mid)
            return data
        finally:
            with self.lock:
                self.pending.pop(rid,None)
                self.ready.pop(rid,None)

    def _disconnect(self):
        with self.lock:
            self.disconnected=True
            self.ready.clear()
            for _,_,_,output in self.pending.values():
                output.put_nowait(None)
            self.pending.clear()

    def _read(self):
        try:
            for row in self.proc.stdout:
                obj=json.loads(row)
                if not isinstance(obj,dict) or not isinstance(obj.get('id'),str):
                    break
                with self.lock:
                    rec=self.pending.pop(obj['id'],None)
                    self.ready.pop(obj['id'],None)
                    if rec:
                        rec[3].put_nowait(obj)
        except (OSError,ValueError):
            pass
        finally:
            self._disconnect()

    def _control(self,actions=False):
        channel=self.actions if actions else self.sock
        with channel.makefile('rb') as stream:
            for raw in stream:
                q=json.loads(raw)
                rid=q.get('id')
                with self.lock:
                    rec=self.pending.get(rid)
                out={}
                try:
                    require(rec,'not pending')
                    bound,current,action,_=rec
                    require((q['phase']=='invoke')==actions,'wrong channel')
                    if actions:
                        require(action and current()==bound.ctx and time.time()<bound.expires and
                                all(q.get(k)==v for k,v in bound.expected.items()),'unauthorized action')
                        with self.lock:
                            require(self.pending.get(rid) is rec and self.proc.poll() is None,
                                    'request ended')
                            target=self.ready.pop(rid)
                        modes.advanced(self.store,bound.ctx.sender)
                        if bound.create or q.get('name') in ('find','resolve'):
                            require(q.get('target') is None, 'bad action')
                        else:
                            require(bound.writes and target==q.get('target') and q['mid']==bound.message_id,
                                    'unverified dispatch')
                            with closing(links.existing(self.store)) as db:
                                links.claim(db,q['mid'],bound.ctx.sender,target,q.get('parent'))
                        out={'nonce':q['nonce'],'result':action(q)}
                    else:
                        out=bound.answer(q,current())
                        if out and q.get('phase')=='deliver':
                            out['link_protocol']=links.PROTOCOL
                        if out and bound.phase is None and (bound.create or bound.writes or
                                                          q['name'] in ('find','resolve')):
                            with self.lock:
                                require(self.pending.get(rid) is rec and self.proc.poll() is None,
                                        'request ended')
                                self.ready[rid]=q.get('target')
                except Exception:
                    with self.lock:self.ready.pop(rid,None)
                    out={}
                try:
                    channel.sendall(wire(out))
                except OSError:
                    break

    def close(self):
        self._disconnect()
        with self.writer:
            try:
                self.proc.stdin.close()
            except BrokenPipeError:
                pass
        self.proc.wait(timeout=55)
        for t in self.workers:t.join(timeout=3)
        self.sock.close()
        self.actions.close()
        self.proc.stdout.close()
