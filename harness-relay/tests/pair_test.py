"""No production credentials or hosts. Loopback only, disposable certificates."""
import copy
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import ssl
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from pairing import Pair, digest, generation, validate, RelayError

TOOL=os.getenv("HRELAY_TEST_OPENSSL") or shutil.which("openssl")
B="codex:11111111-1111-4111-a111-111111111111"
D="ag:22222222-2222-4222-b222-222222222222"
IP="127.0.0.1"


def approve(p,plan):
    preview=p.enable(plan)
    assert not preview["changed"] and "cert" not in preview["preview"]["ag"]
    return p.enable(plan,preview["confirm"])


class PairFixture:
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=None if os.name=="nt" else "/tmp")
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.b=Pair(self.home/"B",True)
        self.d=Pair(self.home/"D",True)
        with socket.socket() as s:
            s.bind((IP,0))
            port=s.getsockname()[1]
        self.plan=dict(codex=self.new(self.b,B),ag=self.new(self.d,D),port=port,
                       direction="duplex",protocol="hrelay-peer-1",expires=int(time.time())+300,revision=1)
        self.key=digest(self.plan)

    def new(self,p,address):
        return p.identity(address.split(":")[0],address,self.home,IP,Path(TOOL).resolve())

    def both(self):
        for p in (self.b,self.d):
            approve(p,self.plan)


@unittest.skipUnless(TOOL, "use a trusted OpenSSL 3 executable")
class PairTests(PairFixture,unittest.TestCase):
    def test_wrong_target_and_malformed_inputs(self):
        for fields in (dict(expires=0),dict(direction="other"),dict(port=True),dict(port=80),
                       dict(extra=True),dict(ag=self.plan["codex"])):
            with self.assertRaises(RelayError):
                self.b.enable(dict(self.plan,**fields))
        for fields in (dict(address=B),dict(sha256="f"*64),dict(ip="0.0.0.0"),dict(ip="8.8.8.8")):
            with self.assertRaises(RelayError):
                self.b.enable(dict(self.plan,ag=dict(self.plan["ag"],**fields)))
        self.assertEqual(self.b.status()["state"],"off")

    def test_missing_peer_or_changed_preview(self):
        p=self.b.enable(self.plan)
        with self.assertRaises(RelayError):
            self.b.enable(dict(self.plan,port=self.plan["port"]-1),p["confirm"])
        approve(self.b,self.plan)
        with self.assertRaises(RelayError):
            self.d.active()
        with self.assertRaises(RelayError):
            self.b.enable(self.plan,p["confirm"])
        self.d.stop(True)
        with self.assertRaises(RelayError):
            self.d.enable(self.plan)

    def test_copy_and_expiry(self):
        self.both()
        other=self.home/"copy"
        shutil.copytree(self.b.home,other)
        with self.assertRaises(RelayError):
            Pair(other).active()
        with patch("pairing.time.time",return_value=self.plan["expires"]+1):
            with self.assertRaises(RelayError):
                self.d.reserve(self.key,"a"*24,None,False)

    def test_pause_invalidate_resume(self):
        self.both()
        for p in (self.b,self.d):
            self.assertEqual(p.stop()["state"],"paused")
            with self.assertRaises(RelayError):
                p.reserve(self.key,"1"*24,None,True)
        with self.assertRaises(RelayError):
            self.b.enable(self.plan)
        resume=dict(self.plan,revision=2)
        old=self.b.enable(resume)
        self.b.stop()
        with self.assertRaises(RelayError):
            self.b.enable(resume,old["confirm"])
        for p in (self.b,self.d):
            approve(p,resume)
            self.assertEqual(p.status()["generation"],generation(self.plan))
            with self.assertRaises(RelayError):
                p.active(self.key)

    def test_revoke_and_new_generation(self):
        self.both()
        mid="1"*24
        self.d.reserve(self.key,mid,None,False)
        self.d.settle(self.key,mid,"accepted")
        for p in (self.d,self.b):
            p.stop(True)
            self.assertEqual(Pair(p.home).status()["state"],"revoked")
            self.assertFalse(list(p.home.glob("*.key")))
            with self.assertRaises(RelayError):
                p.enable(self.plan)
        new=dict(self.plan,codex=self.new(self.b,B))
        with self.assertRaises(RelayError):
            self.b.enable(new)
        new["ag"]=self.new(self.d,D)
        approve(self.d,new)
        with self.assertRaises(RelayError):
            self.d.reserve(digest(new),"2"*24,mid,True)
        self.assertEqual(self.d.receipt(mid)["state"],"accepted")

    def test_two_plans_and_stale_workspace(self):
        port,end=self.plan["port"],self.plan["expires"]
        left=self.b.propose(self.d.offer(),port,end)
        right=self.d.propose(self.b.offer(),port,end)
        self.assertEqual(left,right)
        before=self.b.enable(left)
        with self.assertRaises(RelayError):
            self.b.enable(dict(left,expires=end-1),before["confirm"])
        key=self.d.home/(self.d.offer()["instance"]+".key")
        key.unlink()
        with self.assertRaises(FileNotFoundError):
            approve(self.d,right)
        self.assertEqual(self.d.status()["state"],"off")

    def test_original_caller_and_workspace(self):
        import pairing
        self.both()
        caller=lambda:B.split(":")
        with patch.object(pairing.core,"STATE",self.home), patch.object(pairing,"Pair",return_value=self.b):
            with patch.object(pairing.core,"private"):
                with self.assertRaisesRegex(RelayError,"wrong seat"):
                    pairing.cli(["send","e"*24,"hello"],lambda:D.split(":"))
                with self.assertRaisesRegex(RelayError,"wrong seat"):
                    pairing.cli(["send","e"*24,"hello"],caller)
        with self.assertRaises(RelayError):
            self.b.receipt("e"*24)

    def test_duplicate_reservations(self):
        self.both()
        import concurrent.futures
        def reserve(_):
            try:
                self.d.reserve(self.key,"f"*24,None,False)
                return True
            except RelayError:
                return False
        with concurrent.futures.ThreadPoolExecutor(6) as ex:
            self.assertEqual(sum(ex.map(reserve,range(12))),1)
        self.assertEqual(self.d.receipt("f"*24)["state"],"pending")



@unittest.skipUnless(TOOL, "use a trusted OpenSSL 3 executable")
class WireTests(PairFixture, unittest.TestCase):
    """Use real TLS on loopback with test-only consumers. Never use a host CLI."""
    def setUp(self):
        super().setUp()
        import peer_wire
        self.wire=peer_wire
        self.deliveries=[]
        self.sessions=[]
        self.both()
        self.addCleanup(self.disarm)

    def disarm(self):
        for t,seat in self.sessions:
            seat.done.set()
        for t,seat in self.sessions:
            t.join(5)
            self.assertFalse(t.is_alive())
        self.sessions.clear()

    def connect(self,server_b=None,client_d=None,*,local=False,drop=False,expect=True):
        server_b=server_b or self.b
        client_d=client_d or self.d
        left,right=[self.wire.Session(p, lambda uid,text: self.deliveries.append(
            (uid,json.loads(text.splitlines()[1])))) for p in (server_b,client_d)]
        original=right.receive
        if drop:
            def no_ack(packet):
                original(packet)
                raise EOFError("test disconnect immediately after host acceptance")
            right.receive=no_ack
        with socket.socket() as listener:
            listener.bind((IP,0));listener.listen(1)
            y=socket.create_connection(listener.getsockname(),timeout=3)
            x=listener.accept()[0]
        failures=[]
        def run(session,conn,ctx,options):
            try:
                conn.settimeout(3)
                with conn,ctx.wrap_socket(conn,**options) as channel:
                    session.run(channel,local_server=local)
            except Exception as exc:
                failures.append(type(exc).__name__)
        for seat,conn,opts in ((left,x,dict(server_side=True)),(right,y,dict(
                server_hostname=client_d.active()["plan"]["codex"]["instance"]+".invalid"))):
            th=threading.Thread(target=run,args=(seat,conn,seat.pair.context(seat.info),opts),daemon=True)
            self.sessions.append((th,seat))
            th.start()
        if expect:
            for _,seat in self.sessions:
                self.assertTrue(seat.ready.wait(4),failures)
        else:
            for th,seat in self.sessions:
                th.join(5)
                self.assertFalse(th.is_alive())
                self.assertFalse(seat.ready.is_set())
            self.assertTrue(failures)
        return left,right

    def call(self,seat,mid,parent=None,check=False):
        req=dict(binding=seat.key,id=mid,op="check" if check else "reply" if parent else "send")
        if not check:
            req.update(parent=parent,text="wire-only test 审核")
        return seat.local_call(req)

    def test_native_local_endpoint(self):
        # A filesystem entry can exist before listen(). Only the serving endpoint
        # may signal readiness. Exercise the real pipe on Windows as well.
        left,right=self.connect(local=True)
        result=self.wire.submit(self.b,dict(binding=left.key,id="a"*24,op="send",
                                             parent=None,text="wire-only test 审核"))
        self.assertEqual(result["state"],"accepted")
        self.assertEqual(len(self.deliveries),1)
        self.assertNotIn(b"wire-only test",self.b.path.read_bytes())
        self.assertNotIn(b"wire-only test",self.d.path.read_bytes())

    def test_roundtrip_and_reverse(self):
        left,right=self.connect()
        for idx,(src,dst,first,second) in enumerate(((left,right,"accepted","queued"),
                                                     (right,left,"queued","accepted"))):
            mid,rid=str(idx+1)*24,str(idx+3)*24
            self.assertEqual(self.call(src,mid)["state"],first)
            self.assertEqual(self.call(dst,rid,mid)["state"],second)
            self.assertEqual(src.pair.receipt(mid)["replies"],[dict(mid=rid,state=second)])
            self.assertIn("error",self.call(src,mid))
            self.assertIn("error",self.call(src,"9"*24,mid))
            self.assertEqual(self.deliveries[-1][1]["reply_to"],mid)
        self.assertEqual(len(self.deliveries),4)

    def test_stop_while_host_already_accepted(self):
        start=threading.Event()
        go=threading.Event()
        left,right=self.connect()
        def hold(uid,text):
            start.set()
            go.wait(3)
        right.deliver=hold
        mid="a"*24
        result=[]
        send=threading.Thread(target=lambda: result.append(self.call(left,mid)))
        send.start()
        try:
            self.assertTrue(start.wait(3))
            self.d.stop(True)
            with self.assertRaises(RelayError):
                right.receive(dict(op="send",id="b"*24,text="late",parent=None))
        finally:
            go.set()
            send.join(5)
        self.assertEqual(self.d.receipt(mid)["state"],"accepted")
        self.assertEqual(self.d.status()["state"],"revoked")
        self.assertEqual(len(result),1)

    def test_unknown_then_query_without_retry(self):
        left,right=self.connect(drop=True)
        mid="5"*24
        self.assertIn("error",self.call(left,mid))
        self.disarm()
        self.assertEqual(self.b.receipt(mid)["state"],"unknown")
        self.assertEqual(self.d.receipt(mid)["state"],"accepted")
        left,right=self.connect()
        self.assertEqual(self.call(left,mid,check=True)["state"],"accepted")
        self.assertIn("error",self.call(left,mid))
        self.assertEqual(len(self.deliveries),1)

    def test_recover_across_pause_with_original_revision(self):
        left,_=self.connect(drop=True)
        mid="7"*24
        self.assertIn("error",self.call(left,mid))
        self.disarm()
        for p in (self.b,self.d):
            p.stop()
            approve(p,dict(self.plan,revision=2))
        left,right=self.connect()
        self.assertEqual(self.call(left,mid,check=True)["state"],"accepted")
        self.assertEqual(self.b.receipt(mid)["binding"],self.key)
        self.assertEqual(self.call(right,"8"*24,mid)["state"],"queued")
        self.assertEqual(len(self.deliveries),2)

    def test_reply_before_original_receipt(self):
        left,_=self.connect(drop=True)
        mid="7"*24
        self.assertIn("error",self.call(left,mid))
        self.disarm()
        self.assertEqual(self.b.receipt(mid)["state"],"unknown")
        left,right=self.connect()
        with self.assertRaises(RelayError):
            left.receive(dict(op="reply",id="9"*24,text="reject",parent=mid,
                              proof=dict(id=mid,binding="wrong",state="accepted")))
        self.assertEqual(self.b.receipt(mid)["state"],"unknown")
        self.assertEqual(self.call(right,"8"*24,mid)["state"],"queued")
        self.assertEqual(self.b.receipt(mid)["state"],"accepted")
        self.assertEqual(len(self.deliveries),2)

    def test_offline_revoke_then_restart(self):
        left,right=self.connect()
        self.assertEqual(self.call(left,"d"*24)["state"],"accepted")
        self.disarm()
        self.b.stop(True)
        self.assertFalse(self.b.status()["peerStopConfirmed"])
        self.assertEqual(self.d.status()["state"],"enabled")
        with self.assertRaises(RelayError):
            self.wire.Session(Pair(self.b.home),None)
        self.assertEqual(len(self.deliveries),1)

    def test_online_stop_and_resume(self):
        left,right=self.connect()
        self.d.stop()
        self.assertTrue(left.done.wait(4))
        self.assertTrue(right.done.wait(4))
        self.assertEqual(self.b.status()["state"],"paused")
        self.assertTrue(self.d.status()["peerStopConfirmed"])
        self.disarm()
        revised=dict(self.plan,revision=2)
        for p in (self.d,self.b):
            approve(p,revised)
        left,right=self.connect()
        self.b.stop(True)
        self.assertTrue(left.done.wait(4))
        self.assertTrue(right.done.wait(4))
        self.assertEqual(self.d.status()["state"],"revoked")
        self.assertTrue(self.b.status()["peerStopConfirmed"])
        self.assertTrue(self.b.stop(True)["peerConfirmed"])
        self.assertTrue(self.b.status()["peerStopConfirmed"])
        self.assertEqual(self.deliveries,[])

    def test_mismatched_plans(self):
        self.d.stop()
        approve(self.d,dict(self.plan,revision=2))
        self.connect(expect=False)
        self.assertEqual(self.deliveries,[])

    def test_other_tls_identity_fails(self):
        alt=Pair(self.home/"other",True)
        wrong=dict(self.plan,ag=self.new(alt,D))
        approve(alt,wrong)
        self.connect(client_d=alt,expect=False)
        self.assertEqual(self.deliveries,[])

    def test_cross_role_and_replay_rejected(self):
        left,right=self.connect()
        mid="d"*24
        self.assertEqual(self.call(left,mid)["state"],"accepted")
        for bad in (dict(op="send",id=mid,parent=None,text="again"),
                    dict(op="send",id="b"*24,parent=None,text="bad",target=B),
                    dict(op="execute",id="c"*24,parent=None,text="bad")):
            with self.assertRaises(RelayError):
                right.receive(bad)
        self.assertEqual(len(self.deliveries),1)


if __name__=="__main__":
    unittest.main(verbosity=2)
