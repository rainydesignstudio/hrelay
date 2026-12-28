"""Local-only 0.1.3 regression. All identities are synthetic, no desktop launch."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from mcp_context import Context,digest
from host_bridge import Bridge
from codex_host import CodexHost
from relay_core import LocalBinding
sys.path.insert(0,str(Path(__file__).resolve().parent))
from mcp_test import permit
from relay_core import RelayError

def uid():return str(uuid.uuid4())
A,B,C='codex:'+uid(),'codex:'+uid(),'ag:'+uid()

class Hosts(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir=Path(tmp.name).resolve()
        permit(self.dir,(A,C))
        self.bridge=Bridge('lab',self.dir)
        self.addCleanup(self.bridge.close)
        self.ctx=lambda:Context('lab',A,'CX',{C:'AG'})
        self.args=dict(host='codex',title='qa',workspace='lab',request_id='one',dry_run=False)
        self.calls=0
        self.new=uid()
        self.expires=int(time.time())+90

    def action(self,q):
        self.calls+=1
        return dict(state='verified',workspace='lab',title='qa',id=self.new)

    def create(self,action=None,**kw):
        args=dict(self.args,**kw)
        return self.bridge.call(self.ctx,'create_session',args,self.expires,
              create_grant=digest(args),action=action or self.action)

    def test_preview_and_independent_grant(self):
        self.args.pop('dry_run')
        self.assertEqual(self.create(lambda q:{'state':'ready'})['state'],'ready')
        with self.assertRaises(RelayError):
            self.bridge.call(self.ctx,'create_session',self.args,self.expires,action=self.action)
        with self.assertRaises(RelayError):
            self.create(workspace='wrong',dry_run=False)
        with self.assertRaises(RelayError):
            self.create(extra='no')
        self.assertEqual(self.calls,0)
        self.assertEqual(self.create(dry_run=False)['address'],'codex:'+self.new)

    def test_atomic_slot_and_replay(self):
        with ThreadPoolExecutor(4) as pool:
            answers=list(pool.map(lambda _:self.create(),range(6)))
        self.assertEqual(self.calls,1)
        self.assertEqual(self.create()['session_id'],self.new)
        self.assertIn('verified',[r['state'] for r in answers])
        for args in (dict(title='changed'),dict(request_id='two'),dict(request_id='three',title='QA')):
            with self.assertRaises(RelayError):self.create(**args)
        self.assertEqual(self.calls,1)

    def test_unknown_and_partial_do_not_retry(self):
        def lost(q):raise TimeoutError()
        self.assertEqual(self.create(lost)['state'],'unknown')
        self.assertEqual(self.create()['state'],'unknown')
        self.assertEqual(self.calls,0)
        def mismatch(q):return dict(state='verified',title='wrong',workspace='lab',id=self.new)
        with self.assertRaises(RelayError):
            self.create(mismatch,request_id='second',title='other',prompt='private seed')
        result=self.create(mismatch,request_id='second',title='other')
        self.assertEqual(result['state'],'created')
        self.assertNotIn('address',result)
        self.assertEqual(result['session_id'],self.new)
        self.assertNotIn(b'private seed',(self.dir/'.local/share/harness-relay/routes.sqlite3').read_bytes())

    def test_identity_while_delivery_waits(self):
        waiting=threading.Event()
        received=threading.Event()
        def dispatch(q):
            waiting.set()
            if not received.wait(4):return {}
            return dict(id=q['mid'],target=C,state='accepted')
        with ThreadPoolExecutor(2) as pool:
            task=pool.submit(self.bridge.call,self.ctx,'send',dict(target=C,text='probe'),self.expires,action=dispatch)
            self.assertTrue(waiting.wait(2))
            other=lambda:Context('lab',C,'AG',{A:'CX'})
            self.assertEqual(self.bridge.call(other,'whoami',{},self.expires)['address'],C)
            received.set()
            self.assertEqual(task.result()['state'],'accepted')

    def test_worker_exit_wakes_multiple_calls_and_invalidates_old_binding(self):
        arrived,release=threading.Event(),threading.Event()
        actions=[]
        def deliver(q):
            actions.append((q['mid'],q['id']))
            arrived.set()
            release.wait(8)
            return dict(id=q['mid'],target=C,state='accepted')
        second_id='e'*24
        db=self.dir/'.local/share/harness-relay/routes.sqlite3'
        with ThreadPoolExecutor(2) as pool:
            try:
                first=pool.submit(self.bridge.call,self.ctx,'send',dict(target=C,text='first'),
                                  self.expires,action=deliver)
                self.assertTrue(arrived.wait(4))
                generated,request=actions[0]
                self.assertNotEqual(generated,request)
                second=pool.submit(self.bridge.call,self.ctx,'send',
                                   dict(target=C,text='second',id=second_id),self.expires,action=deliver)
                deadline=time.monotonic()+4
                with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as read, read:
                    while read.execute("SELECT count(*) FROM messages WHERE state='pending'").fetchone()[0]!=2:
                        self.assertLess(time.monotonic(),deadline)
                        time.sleep(.01)
                self.bridge.proc.terminate()
                for task,mid in ((first,generated),(second,second_id)):
                    with self.assertRaises(RelayError) as error:
                        task.result(timeout=3)
                    self.assertEqual((error.exception.code,error.exception.mid),('DELIVERY_UNCERTAIN',mid))
                self.assertFalse(self.bridge.pending or self.bridge.ready)
                with self.assertRaises(RelayError) as closed:
                    self.bridge.call(self.ctx,'send',dict(target=C,text='again',id=second_id),
                                     self.expires,action=deliver)
                self.assertEqual(closed.exception.code,'WORKER_DISCONNECTED')
            finally:
                release.set()
        replacement=Bridge('lab',self.dir)
        self.addCleanup(replacement.close)
        for mid in (generated,second_id):
            rec=replacement.call(self.ctx,'receipt',dict(id=mid),self.expires)
            self.assertEqual(rec['state'],'pending')
            with self.assertRaises(RelayError):
                replacement.call(self.ctx,'send',dict(target=C,text='duplicate',id=mid),
                                 self.expires,action=deliver)
        self.assertEqual(len(actions),1)

    def test_worker_disconnect_before_callback_cannot_reuse_authority(self):
        ready,release=threading.Event(),threading.Event()
        checks=[]
        def current():
            checks.append(1)
            if len(checks)==4:  # action, following caller, binding and delivery checks
                ready.set()
                release.wait(6)
            return self.ctx()
        with ThreadPoolExecutor(1) as pool:
            try:
                send=pool.submit(self.bridge.call,current,'send',dict(target=C,text='hold'),
                                 self.expires,action=self.action)
                self.assertTrue(ready.wait(3))
                self.bridge.proc.terminate()
                with self.assertRaises(RelayError) as err:
                    send.result(timeout=3)
                self.assertEqual(err.exception.code,'DELIVERY_UNCERTAIN')
            finally:
                release.set()
        for worker in self.bridge.workers:
            worker.join(1)
        self.assertEqual(self.calls,0)
        self.assertFalse(self.bridge.pending or self.bridge.ready)

    def test_late_reply_visible_by_original_id_without_resend(self):
        seen=[]
        gate,release=threading.Event(),threading.Event()
        def host(q):
            seen.append(q['mid'])
            if q['name']=='reply':
                gate.set()
                release.wait(7)
            return dict(id=q['mid'],target=q['target'],state='queued')
        mid=self.bridge.call(self.ctx,'send',dict(target=C,text='request'),self.expires,action=host)['id']
        peer=lambda:Context('lab',C,'AG',{A:'CX'})
        with ThreadPoolExecutor(1) as pool:
            try:
                task=pool.submit(self.bridge.call,peer,'reply',dict(reply_to=mid,text='observed'),
                                 self.expires,action=host)
                self.assertTrue(gate.wait(3))
                rec=self.bridge.call(self.ctx,'receipt',dict(id=mid),self.expires)
                self.assertEqual(rec['unconfirmed_replies'],dict(pending=1,unknown=0))
                self.assertEqual(rec['replies'],[])
            finally:
                release.set()
            rid=task.result(timeout=3)['id']
        rec=self.bridge.call(self.ctx,'receipt',dict(id=mid),self.expires)
        self.assertEqual(rec['replies'],[rid])
        self.assertNotIn('unconfirmed_replies',rec)
        self.assertEqual(seen,[mid,rid])

    def test_revoke_before_dispatch(self):
        seen=[]
        def current():
            seen.append(1)
            return self.ctx() if len(seen)<3 else None
        with self.assertRaises(RelayError):
            self.bridge.call(current,'send',dict(target=C,text='x'),self.expires,action=self.action)
        self.assertEqual(self.calls,0)
        self.assertEqual(self.bridge.call(self.ctx,'whoami',{},self.expires)['address'],A)

    def test_host_rechecks_link_after_current_callback(self):
        import links
        calls=[]
        def current():
            calls.append(1)
            if len(calls)==4:
                with closing(links.existing(self.bridge.store)) as db:
                    links.transition(db,'pause',[A,C])
            return self.ctx()
        with self.assertRaises(RelayError):
            self.bridge.call(current,'send',dict(target=C,text='must not cross'),
                             self.expires,action=self.action)
        self.assertGreaterEqual(len(calls),4)
        self.assertEqual(self.calls,0)

    def test_scoped_directory(self):
        row=dict(workspace='lab',instance='AG',address=C,title='friend',state='idle')
        def lookup(q):return dict(rows=[row,dict(row,workspace='other'),dict(row,address='ag:'+uid())])
        self.assertEqual(self.bridge.call(self.ctx,'find',dict(host='ag'),self.expires,
                                          action=lookup),[dict(address=C,title='friend',state='idle')])
        with self.assertRaises(RelayError):
            self.bridge.call(self.ctx,'resolve',dict(target='ag:friend'),self.expires,action=lambda q:dict(rows=[row,row]))

    def test_project_mapping(self):
        cx=CodexHost.__new__(CodexHost)
        cx.folder=self.dir
        row={'id':'local-id','roots':[dict(path=str(self.dir))]}
        cx.rpc=lambda *a,**kw:dict(data=[row])
        self.assertEqual(cx.local_project(),'local-id')
        for data in ([],[row,row]):
            cx.rpc=lambda *a,**kw:dict(data=data)
            with self.assertRaises(RelayError):cx.local_project()

    def test_ag_isolation_and_reload(self):
        with self.assertRaises(RelayError):
            self.create(host='ag')
        self.assertEqual(self.calls,0)
        path=self.dir/'ag.sock'
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(path));path.chmod(0o600)
            binding=LocalBinding(path)
            path.unlink()
            with socket.socket(socket.AF_UNIX) as new:
                new.bind(str(path));path.chmod(0o600)
                with self.assertRaisesRegex(RelayError,'reloaded'):binding.request({})

if __name__=='__main__':unittest.main(verbosity=2)
