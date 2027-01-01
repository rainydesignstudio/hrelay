"""End-to-end CLI/MCP exercises. Only temporary data and synthetic session IDs."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode=True
T=Path(__file__).resolve().parent
sys.path[:0]=[str(T),str(T.parent/'scripts')]
from mcp_test import A,B,C,D,X,Client,new_id,trusted
from host_bridge import Bridge
from relay_core import RelayError
from codex_host import CodexHost
from mcp_test import permit
import links
from unittest.mock import patch
import hrelay
import handoff

MIN={'task':'research','round':1}
BLOCKED=dict(result='blocked',blocker='write_unverified',next=dict(actor='owner',action='verify'))
CODE={'task':'review','round':2,'object':'change-25','business_workspace':'consumer',
      'package':'tasks/feature-25#review'}
RESULT={'base_revision':'before','result_revision':'after','evidence':'build/82#checks',
        'result':'ready','next':{'actor':'reviewer','action':'inspect'},
        'resources':[dict(resource='agent-runner',state='released',
                          observed_at=1700000000,evidence='runs/82#release')]}


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        (self.home/'ag').write_text(C.split(':')[1])
        self.cl=self.client()
        if self._testMethodName not in ('test_readonly_mcp_missing_and_restricted_store',
                                         'test_upgrade_without_mutating_old_messages'):
            permit(self.home,(A,C),(B,C),(A,D))

    def client(self,workspace='lab'):
        c=Client(self.home,workspace=workspace)
        self.addCleanup(c.close)
        c.init()
        return c

    def send(self,meta=MIN,**args):
        return self.cl.call(A,'send',target=C,handoff=meta,**args)['id']

    def reply(self,mid,meta=None,**kw):
        if meta is not None:kw['handoff']=meta
        return self.cl.call(C,'reply',reply_to=mid,**kw)

    def receipt(self,mid):
        return self.cl.call(A,'receipt',id=mid)

    def test_only_a_report_can_describe_a_block(self):
        m=self.send(CODE)
        silent=self.client().call(A,'receipt',id=m)
        self.assertEqual((silent['association'],silent['receipts']),('unconfirmed',[]))
        self.assertNotIn('blocker',silent['handoff'])
        for missing in ('blocker','next'):
            ref=self.send(CODE)
            rid=self.reply(ref,{k:v for k,v in BLOCKED.items() if k!=missing})['id']
            self.assertEqual(self.receipt(ref)['association'],'needs_review')
            for key in (ref,rid):
                self.assertIn('incomplete_blocker',self.receipt(key)['needs_review'])
        r=self.reply(m,BLOCKED)
        restored=self.client().call(A,'receipt',id=m)
        self.assertEqual(restored['association'],'linked')
        self.assertEqual(restored['receipts'][0]['handoff'],dict(CODE,kind='reply',**BLOCKED))
        self.assertTrue(self.reply(m,BLOCKED,id=r['id'])['duplicate'])
        self.assertEqual(self.receipt(m)['replies'],[r['id']])

    def test_renewal_does_not_reopen_old_reply_rights(self):
        first=self.send(CODE)
        rid=new_id()
        with closing(sqlite3.connect(self.cl.db)) as db:
            links.transition(db,'revoke',[A,C])
        self.reply(first,BLOCKED,id=rid,fail=True)
        permit(self.home,(A,C))
        self.reply(first,BLOCKED,id=rid,fail=True)
        self.assertFalse((self.home/rid).exists())
        self.assertEqual(self.receipt(first)['receipts'],[])
        second=self.send(dict(CODE,round=3))
        self.reply(second,BLOCKED)
        self.assertEqual(self.receipt(first)['association'],'unconfirmed')
        self.assertEqual(self.receipt(second)['receipts'][0]['handoff']['round'],3)

    def test_report_with_uncertain_parent_or_ambiguous_fields(self):
        self.cli(A,'register','test')
        self.cli(A,'send',C,'fixture','--dry-run')  # aliases no longer initialize the ledger
        m,r=new_id(),new_id()
        meta=dict(CODE,kind='reply',**BLOCKED)
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            now=int(time.time())
            db.executemany('INSERT INTO messages VALUES (?,?,?,?,?,?)',
                           [(m,A,C,None,'pending',now),(r,C,A,m,'queued',now)])
            handoff.save(db,m,CODE)
            handoff.save(db,r,meta)
        uncertain=self.cli(A,'receipt',m)
        self.assertIn('transport_unconfirmed',uncertain['needs_review'])
        self.assertEqual(uncertain['association'],'needs_review')
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            db.execute("UPDATE messages SET state='accepted' WHERE mid=?",(m,))
        args=('receipt',m,'--reply-id',r)
        self.assertEqual(self.cli(A,*args)['reply_check']['result'],'matched')
        with closing(sqlite3.connect(self.cl.db)) as db:
            incomplete={k:v for k,v in meta.items() if k!='next'}
            for changed,visible in ((dict(meta,round=9),[]),(CODE,[]),(incomplete,[r])):
                with db:
                    db.execute('UPDATE handoffs SET meta=? WHERE mid=?',(json.dumps(changed),r))
                self.assertEqual(self.cli(A,*args)['reply_check']['result'],'needs_review')
                self.assertEqual(self.cli(A,'receipt',m)['replies'],visible)
            with db:
                raw='{"result":"ready",'+json.dumps(meta)[1:]
                db.execute('UPDATE handoffs SET meta=? WHERE mid=?',(raw,r))
            self.assertEqual(self.cli(A,'receipt',m,fail=True)['code'],'STORE_INVALID')

    def test_readonly_minimal_and_offline(self):
        m=self.send(text='Private business question')
        self.assertEqual(self.receipt(m)['association'],'unconfirmed')
        r=self.reply(m,text='Private business answer')
        self.assertEqual(r['handoff'],{**MIN,'kind':'reply'})
        for mid in (m,r['id']):
            packet=json.loads((self.home/mid).read_bytes())
            self.assertEqual(packet['handoff']['task'],'research')
        late=self.client().call(A,'receipt',id=m)
        self.assertEqual(late['replies'],[r['id']])
        self.assertEqual(late['receipts'][0]['state'],'queued')
        self.assertNotIn('Private business',json.dumps(late))
        self.assertNotIn(b'Private business',self.cl.db.read_bytes())
        self.assertNotIn('resources',late['receipts'][0]['handoff'])

    def test_pair_checks_binding_viewer_and_redacts_invalid_reply(self):
        self.cli(A,'register','test')
        self.cli(A,'send',C,'fixture','--dry-run')  # aliases no longer initialize the ledger
        mid,rid=new_id(),new_id()
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            now=int(time.time())
            db.executemany('INSERT INTO messages VALUES (?,?,?,?,?,?)',
                           [(mid,A,C,None,'accepted',now),(rid,C,A,mid,'queued',now)])
            handoff.save(db,mid,dict(MIN))
            handoff.save(db,rid,dict(MIN,kind='reply',result='checked'))
        args=('receipt',mid,'--reply-id',rid)
        self.cli(B,*args,fail=True)
        self.assertEqual(self.cli(A,*args)['reply_check']['result'],'matched')
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            db.execute("UPDATE messages SET state='unknown' WHERE mid=?",(rid,))
        self.assertEqual(self.cli(C,*args)['reply_check']['state'],'unknown')
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            db.execute('UPDATE handoffs SET meta=? WHERE mid=?',
                       (json.dumps(dict(MIN,round=9,kind='reply',result='private')),rid))
        mismatch=self.cli(A,*args)
        self.assertEqual(mismatch['reply_check']['result'],'needs_review')
        self.assertEqual(mismatch['receipts'],[])
        self.assertNotIn('private',json.dumps(mismatch))
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            db.execute('UPDATE handoffs SET meta=? WHERE mid=?',('null',rid))
        self.assertEqual(self.cli(A,*args,fail=True)['code'],'STORE_INVALID')

    def test_readonly_mcp_missing_and_restricted_store(self):
        self.cl.call(A,'receipt',id=new_id(),fail=True)
        self.assertFalse(self.cl.db.parent.exists())
        permit(self.home,(A,C))
        mid=self.send()
        rid=self.reply(mid)['id']
        image=self.cl.db.read_bytes()
        self.cl.db.chmod(0o400)
        self.cl.db.parent.chmod(0o500)
        try:
            before={f.name:f.stat().st_mtime_ns for f in self.cl.db.parent.iterdir()}
            self.assertEqual(self.receipt(mid)['replies'],[rid])
            self.cl.call(B,'receipt',id=mid,fail=True)
            self.cli(A,'receipt',mid,'--reply-id',rid,fail=True)
            self.assertEqual(image,self.cl.db.read_bytes())
            self.assertEqual(before,{f.name:f.stat().st_mtime_ns for f in self.cl.db.parent.iterdir()})
        finally:
            self.cl.db.parent.chmod(0o700)
            self.cl.db.chmod(0o600)

    def test_code_review_immutable_and_amendments(self):
        m=self.send(CODE)
        r=self.reply(m,RESULT)
        self.assertEqual(r['handoff']['business_workspace'],'consumer')
        self.assertEqual(r['handoff']['package'],CODE['package'])
        s=self.reply(m,dict(kind='supplement',amends=r['id'],evidence='logs/82'))
        c=self.reply(m,dict(kind='correction',amends=r['id'],evidence='build/83'))
        result=self.receipt(m)
        self.assertEqual(result['association'],'linked')
        self.assertCountEqual(result['replies'],[x['id'] for x in (r,s,c)])
        for x in result['receipts']:
            self.assertEqual(x['reply_to'],m)
            if x['id']==r['id']:
                self.assertEqual(x['handoff']['evidence'],RESULT['evidence'])
            else:self.assertEqual(x['handoff']['amends'],r['id'])
        for k in CODE:
            self.reply(m,{k:7 if k=='round' else 'conflict'},fail=True)
        self.assertEqual(len(self.receipt(m)['receipts']),3)

    def test_cross_delivery_and_competing_corrections(self):
        m=self.send()
        another=self.send()
        r=self.reply(m)['id']
        amend=dict(kind='correction',amends=r,evidence='case/one')
        self.reply(another,amend,fail=True)
        self.reply(m,dict(amend,amends=new_id()),fail=True)
        self.reply(m,dict(kind='supplement'),fail=True)
        self.reply(m,dict(amends=r),fail=True)
        self.cl.call(A,'reply',reply_to=r,fail=True,text='wrong root')
        self.reply(m,amend)
        self.reply(m,dict(amend,evidence='case/two'))
        rr=self.receipt(m)
        self.assertIn('competing_corrections',rr['needs_review'])
        self.assertEqual(len(rr['receipts']),3)
        self.assertEqual(self.receipt(another)['receipts'],[])

    def test_mcp_scope_both_ends_and_unavailable_evidence(self):
        m=self.send()
        r=self.reply(m,dict(evidence='unavailable-file',evidence_state='unreadable'))
        self.assertIn('unreadable',self.receipt(m)['needs_review'])
        self.assertIn('unreadable',self.cl.call(C,'receipt',id=r['id'])['needs_review'])
        self.cl.call(B,'receipt',id=m,fail=True)
        self.cl.call(X,'reply',reply_to=m,fail=True,text='no')
        self.client('other').call(C,'receipt',id=m,fail=True)
        self.cli(A,'receipt',m,fail=True)
        self.cli(C,'reply',m,'no','--dry-run',fail=True)
        self.reply(m,dict(evidence_state='expired'))
        self.assertIn('expired',self.receipt(m)['needs_review'])

    def test_strict_reverse_and_late(self):
        old=self.send()
        new=self.send(dict(MIN,round=2))
        two=self.reply(new,dict(result='revised'))
        one=self.reply(old,dict(result='older'))
        self.assertEqual(self.receipt(new)['replies'],[two['id']])
        self.assertEqual(self.receipt(old)['replies'],[one['id']])
        self.assertEqual(self.receipt(new)['receipts'][0]['handoff']['round'],2)
        replay=self.reply(old,dict(result='older'),id=one['id'])
        self.assertTrue(replay['duplicate'])
        self.assertEqual(len(self.receipt(old)['receipts']),1)
        self.reply(old,dict(result='different'),id=one['id'],fail=True)

    def test_ambiguous_outcome_no_redelivery(self):
        m=self.send()
        rid=new_id()
        self.reply(m,id=rid,text='uncertain',fail=True)
        self.assertEqual(self.receipt(m)['replies'],[])
        self.assertIn('transport_unconfirmed',self.receipt(m)['needs_review'])
        self.assertNotIn('unconfirmed_replies',self.receipt(m))
        self.assertEqual(self.receipt(m)['receipts'][0]['state'],'unknown')
        r=self.reply(m,id=rid,text='never send a second time')
        self.assertTrue(r['duplicate'])
        self.assertEqual(r['state'],'unknown')
        self.assertFalse((self.home/rid).exists())

    def test_expiry_and_missing_link(self):
        m=self.send()
        r=self.reply(m)['id']
        addition=self.reply(m,dict(kind='supplement',amends=r))['id']
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            db.execute('UPDATE messages SET ts=0 WHERE mid=?',(r,))
        image=self.cl.db.read_bytes()
        rec=self.receipt(m)
        self.assertIn('reference_unavailable',rec['needs_review'])
        self.assertNotIn(r,rec['replies'])
        self.assertIn('reference_unavailable', self.receipt(addition)['needs_review'])
        self.assertEqual(self.cl.db.read_bytes(),image)
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            self.assertIsNotNone(db.execute('SELECT mid FROM handoffs WHERE mid=?',(r,)).fetchone())
            db.execute('UPDATE messages SET ts=0 WHERE mid=?',(m,))
        self.assertIn('original_unavailable', self.receipt(addition)['needs_review'])
        self.cl.call(A,'receipt',id=m,fail=True)
        self.send()
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            for table in ('messages','message_scopes','handoffs'):
                self.assertFalse(db.execute('SELECT mid FROM '+table+' WHERE mid IN (?,?)',(m,r)).fetchall())

    def test_input_boundaries(self):
        for bad in [{},dict(MIN,round=0),dict(MIN,round=True),dict(MIN,task=''),
                    dict(MIN,token='secret'),dict(MIN,evidence='https://site?secret=abc'),
                    dict(MIN,body='do not store'),dict(MIN,base_revision='missing-other'),
                    dict(MIN,resources=[{'resource':'machine','state':'released'}]),
                    dict(MIN,next={'actor':'reviewer','action':'inspect','token':'no'})]:
            self.cl.call(A,'send',handoff=bad,target=C,fail=True)
        self.assertEqual(self.cl.call(A,'send',target=C,handoff=MIN,dry_run=True)['state'],'dry-run')
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM messages').fetchone()[0],0)

    def cli(self,sender,*args,fail=False):
        host,uid=sender.split(':')
        key={'codex':'CODEX_THREAD_ID','ag':'ANTIGRAVITY_CONVERSATION_ID','dsh':'DSH_SESSION_ID'}[host]
        proc=subprocess.run([sys.executable,'-IB',str(T.parent/'scripts/hrelay.py'),*args],
              capture_output=True,text=True,timeout=7,env={key:uid,'HOME':str(self.home),'PATH':'/usr/bin:/bin'})
        self.assertEqual(bool(proc.returncode),fail,proc.stderr)
        return json.loads(proc.stderr if fail else proc.stdout)

    def test_cli_existing_sessions_one_shot(self):
        def exchange(src,dst,*args):
            proc=subprocess.Popen([sys.executable,'-IB',str(T.parent/'scripts/hrelay.py'),
                'receive','--from',src,'--timeout','4'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                env={'HOME':str(self.home),'PATH':'/usr/bin:/bin','DSH_SESSION_ID':dst.split(':')[1]})
            try:
                for _ in range(150):
                    if list(self.home.rglob('ds-*.sock')):break
                    time.sleep(.01)
                sent=self.cli(src,*args)
                out,err=proc.communicate(timeout=5)
                self.assertEqual(proc.returncode,0,err)
                msg=json.loads(out.splitlines()[1])
                self.assertEqual(msg['handoff'],sent['handoff'])
                self.assertEqual(msg['text'],'')
                return msg
            finally:
                if proc.poll() is None:proc.terminate();proc.communicate()
        self.cli(A,'send',D,'--handoff','{"task":"one","task":"two","round":1}',fail=True)
        m=exchange(A,D,'send',D,'--handoff',json.dumps(MIN))['id']
        self.cli(B,'receipt',m,fail=True)
        self.assertEqual(self.cli(D,'receipt',m)['handoff'],MIN)
        draft=self.cli(D,'reply',m,'--handoff','{"result":"checked"}','--dry-run')
        self.assertEqual(draft['handoff']['round'],1)
        self.assertEqual(self.cli(A,'receipt',m)['association'],'unconfirmed')

    def test_receiver_uses_explicit_business_identity(self):
        # This set represents the consumer's operation ledger, not a relay write lock.
        seen=set()
        def consume(mid, *, current_round, human=False, pending=False):
            item=self.cl.call(C,'receipt',id=mid)['handoff']
            if human or pending or current_round!=item['round']:
                return 'stop'
            key=tuple(item.get(k) for k in ('task','object','round'))+(
                item.get('next',{}).get('action'),item.get('base_revision'))
            if None in key:return 'review'
            if key in seen:return 'already handled'
            seen.add(key)
            return 'one action'
        request={**CODE,**RESULT}
        first=self.send(request)
        repeated=self.send(request)
        self.assertNotEqual(first,repeated)
        self.assertEqual(consume(first,current_round=2,human=True),'stop')
        self.assertEqual(consume(first,current_round=2,pending=True),'stop')
        self.assertEqual(consume(first,current_round=3),'stop')
        self.assertEqual(consume(self.send(MIN),current_round=1),'review')
        self.assertFalse(seen)
        self.assertEqual(consume(first,current_round=2),'one action')
        self.assertEqual(consume(repeated,current_round=2),'already handled')
        self.assertEqual(len(seen),1)

    def test_metadata_only_roundtrip_while_origin_offline(self):
        # Stop the original client and worker before the recipient sends its reply.
        origin=Client(self.home)
        try:
            origin.init()
            m=origin.call(A,'send',target=C,handoff=MIN)['id']
        finally:
            origin.close()
        r=self.reply(m,dict(result='reviewed',next=dict(actor='owner',action='decide')))
        for mid in (m,r['id']):
            packet=json.loads((self.home/mid).read_bytes())
            self.assertEqual(packet['text'],'')
            self.assertEqual(packet['handoff']['task'],MIN['task'])
        self.assertEqual(packet['reply_to'],m)
        restored=self.client().call(A,'receipt',id=m)
        self.assertEqual(restored['receipts'][0]['handoff']['next']['action'],'decide')
        self.assertEqual(restored['replies'],[r['id']])

    def test_upgrade_without_mutating_old_messages(self):
        state=self.home/'.local/share/harness-relay'
        state.mkdir(mode=0o700,parents=True,exist_ok=True)
        mid=new_id()
        with closing(sqlite3.connect(self.cl.db)) as db, db:
            db.execute('CREATE TABLE messages(mid TEXT PRIMARY KEY,src,dst,parent,state,ts)')
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(mid,A,C,None,'queued',int(time.time())))
        prior=self.cli(A,'receipt',mid)
        self.assertNotIn('handoff',prior)
        self.assertEqual(prior['state'],'queued')
        self.cli(C,'reply',mid,'--handoff','{"result":"wrong"}','--dry-run',fail=True)
        self.assertEqual(prior,self.cli(A,'receipt',mid))

    def test_unaware_sidecar_never_swallows_metadata(self):
        with closing(sqlite3.connect(':memory:')) as db, db:
            db.execute('CREATE TABLE messages(mid TEXT PRIMARY KEY,src,dst,parent,state,ts)')
            handoff.install(db)
            links.install(db)
            token=links.transition(db,'enable',(A,C))['confirm']
            links.transition(db,'enable',(A,C),token)
            status={'link':1,'version':hrelay.VERSION,'instance':'fixture','senders':['codex'],'agentapi':True}
            with patch.object(hrelay,'rpc',return_value=status) as rpc:
                with self.assertRaisesRegex(RelayError,'lacks handoff'):
                    hrelay.send(db,A.split(':'),C.split(':'),'',handoff_data=MIN)
                rpc.assert_called_once_with(op='status')
            self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone()[0],0)

    def test_native_concurrent_proof_and_retry(self):
        bridge=Bridge('lab',self.home)
        self.addCleanup(bridge.close)
        waiting=threading.Event()
        arrived=threading.Event()
        calls=[]
        def action(q):
            calls.append(q)
            self.assertEqual(q['handoff'],MIN)
            waiting.set()
            if not arrived.wait(4):raise TimeoutError
            return dict(id=q['mid'],target=C,state='accepted')
        args=dict(target=C,handoff=MIN,id=new_id())
        def send():
            return bridge.call(lambda:trusted(A),'send',args,int(time.time())+15,action=action)
        with ThreadPoolExecutor(2) as pool:
            future=pool.submit(send)
            self.assertTrue(waiting.wait(2))
            self.assertEqual(bridge.call(lambda:trusted(C),'whoami',{},int(time.time())+10)['address'],C)
            self.assertTrue(send()['duplicate'])
            arrived.set()
            self.assertEqual(future.result()['state'],'accepted')
        self.assertEqual(len(calls),1)

    def test_existing_threads_only(self):
        uid=A.split(':')[1]
        host=CodexHost.__new__(CodexHost)
        host.folder=self.home
        host.project='known'
        host.local_project=lambda:'known'
        host.ids={}
        row=dict(name='qa',id=uid,projectId='known',cwd=str(self.home),
                 ephemeral=False,status={'type':'notLoaded'})
        lookup=[row]
        host.find=lambda name,active_only:lookup
        ops=[]
        def rpc(method,**kw):
            ops.append(method)
            self.assertEqual(kw['threadId'],uid)
            return dict(thread=dict(row,status={'type':'idle'}) if method=='thread/resume' else row)
        host.rpc=rpc
        self.assertEqual(host.attach(uid,'qa'),'notLoaded')
        self.assertEqual(host.attach(uid,'qa',resume=True),'idle')
        lookup.append(row)
        with self.assertRaises(RelayError):host.attach(uid,'qa',resume=True)
        self.assertEqual(ops,['thread/read','thread/read','thread/resume'])
        self.assertFalse(hasattr(__import__('ag_host'),'service'))

    def test_native_metadata_delivery_and_reply(self):
        bridge=Bridge('lab',self.home)
        self.addCleanup(bridge.close)
        seen=[]
        def adapter(q):
            seen.append(q)
            return dict(id=q['mid'],target=q['target'],state='accepted')
        def invoke(role,name,args):
            return bridge.call(lambda:trusted(role),name,args,int(time.time())+20,action=adapter)
        m=invoke(A,'send',dict(target=C,handoff=CODE))
        r=invoke(C,'reply',dict(reply_to=m['id'],handoff=RESULT))
        self.assertEqual(seen[0]['handoff'],CODE)
        self.assertEqual(seen[1]['handoff'],dict(CODE,**RESULT,kind='reply'))
        self.assertEqual(seen[1]['parent'],m['id'])
        self.assertEqual(invoke(A,'receipt',dict(id=m['id']))['replies'],[r['id']])

    def test_plain_messages_keep_legacy_receipts(self):
        original=self.cl.call(A,'send',target=C,text='hello')
        self.reply(original['id'],dict(result='outside'),fail=True)
        answer=self.reply(original['id'],text='world')
        r=self.receipt(original['id'])
        self.assertEqual(r['replies'],[answer['id']])
        self.assertFalse({'receipts','handoff','association'} & r.keys())
        self.assertNotIn('handoff',json.loads((self.home/answer['id']).read_bytes()))


if __name__=='__main__':unittest.main(verbosity=2)
