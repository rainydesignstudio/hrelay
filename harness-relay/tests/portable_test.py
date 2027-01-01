"""One isolated installation, with a local test peer and no external messaging."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

PKG = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PKG/"scripts"))
import local_platform as local
import relay_core as core

CX = "codex:11111111-1111-4111-a111-111111111111"
AG = "ag:22222222-2222-4222-b222-222222222222"
DS = "dsh:session-33333333-3333-4333-8333-333333333333"
OTHER = "ag:44444444-4444-4444-8444-444444444444"


def receiver(root, sender=CX):
    import ag_host
    root = Path(root)
    state = root/"var"
    core.STATE = ag_host.STATE = state
    core.SOCK = ag_host.SOCK = state/"ag.sock"
    ag_host.AG = "synthetic-only"
    local.SELECTED_HOSTS = frozenset(("ag", sender.split(":")[0]))

    def sink(args):
        assert args[0] == "synthetic-only" and args[-3:-1] == ["send-message",AG[3:]]
        data = json.loads(args[-1].splitlines()[1])
        assert (data["recipient"],data["sender"],data["text"]) == (AG, sender, "审阅 & 100%")
        with (root.parent/"seen").open("x") as f:
            f.write(data["id"])

    ag_host.run_cli = sink
    with local.lock(root, shared=True):
        ag_host.main()


class LocalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=None if local.WINDOWS else "/tmp")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home/"隔离 profile"
        self.env = {k: v for k, v in os.environ.items() if k.upper() in
                    {"WINDIR","SYSTEMROOT","TEMP","TMP","TMPDIR","LANG","PATH","SYSTEMDRIVE"}}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home),
                        CODEX_HOME=str(self.home/".codex"), LANG="en_US.UTF-8")
        self.py = [sys.executable, "-IB"]

    def call(self, args, fail=False, identity=None):
        p = subprocess.run(args, env={**self.env, **(identity or {})}, stdin=subprocess.DEVNULL,
                           text=True, encoding="utf-8", capture_output=True, timeout=20)
        self.assertEqual(p.returncode != 0, fail, (args, p.stdout[:300], p.stderr[:450]))
        return json.loads(p.stdout or p.stderr)

    def setup(self, *args, fail=False):
        if args[0]=="install" and "--mode" not in args:
            args=(*args,"--mode","standard")
        return self.call([*self.py, PKG/"setup.py", *args, "--root", self.root, "--json"], fail)

    def invoke(self, actor, *args):
        cmd = ([*self.py,PKG/"setup.py","run","--root",self.root,"--","cli"]
               if local.WINDOWS else [self.root/"current/bin/hrelay"])
        host, uid = actor.split(":")
        key = {"codex":"CODEX_THREAD_ID","ag":"ANTIGRAVITY_CONVERSATION_ID",
               "dsh":"DSH_SESSION_ID"}[host]
        return [*cmd,*args], {key:uid}

    def cli(self, *args, actor=CX, fail=False):
        cmd, ident = self.invoke(actor,*args)
        return self.call(cmd, fail, ident)

    def link_dsh(self, sender=AG):
        opts = ["link","enable",sender,DS]
        plan = self.cli(*opts, actor=sender)
        self.cli(*opts,"--confirm",plan["confirm"],actor=sender)

    def waiting(self, seconds=10):
        cmd, env = self.invoke(DS, "receive","--from",AG,"--timeout",str(seconds))
        proc = subprocess.Popen(cmd,env={**self.env,**env},stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,stdin=subprocess.DEVNULL)
        def finish():
            if proc.poll() is None:
                proc.terminate()
            proc.communicate(timeout=6)
        self.addCleanup(finish)
        if local.WINDOWS:
            import _winapi
            name = local.win_native.pipe_name(self.root/"var",dsh_session=DS[4:])
            self.assertNotEqual(name,local.win_native.pipe_name(self.root/"var"))
        until = time.monotonic()+5
        while time.monotonic()<until and proc.poll() is None:
            if local.WINDOWS:
                try:
                    _winapi.WaitNamedPipe(name, 40)
                    return proc
                except OSError:
                    pass
            elif list((self.root/"var").glob('ds-*.sock')):
                return proc
            time.sleep(.02)
        self.fail("one-shot receiver did not become ready")

    def test_dsh_one_shot_and_reply(self):
        self.setup('install','--host','ag','--host','dsh','--apply')
        self.link_dsh()
        self.link_dsh(OTHER)
        self.assertEqual(self.cli("whoami",actor=DS)['address'],DS)
        mid, rid = [uuid.uuid4().hex[:24] for _ in range(2)]
        send = ["send",DS,"临时测试 ☂","--id",mid,"--handoff",'{"task":"probe","round":1}']
        self.assertEqual(self.cli(*send,actor=AG,fail=True)['code'],'RECEIVER_UNAVAILABLE')
        self.assertEqual(self.cli("receipt",mid,actor=AG,fail=True)['code'],'RECEIPT_NOT_FOUND')
        child = self.waiting(18)
        self.cli("receive","--from",AG,"--timeout","1",actor=DS,fail=True)
        self.cli(*send,actor=OTHER,fail=True)
        self.setup("disable","--apply",fail=True)
        self.assertEqual(self.cli(*send,actor=AG)["state"],"delivered")
        line,err=child.communicate(timeout=6)
        self.assertEqual(child.returncode,0,err)
        self.assertEqual(len(line.splitlines()),2)
        packet=json.loads(line.splitlines()[1])
        self.assertEqual((packet["id"],packet["recipient"],packet["sender"],packet["text"]),
                         (mid,DS,AG,"临时测试 ☂"))
        self.assertTrue(self.cli(*send,actor=AG)['duplicate'])
        proc=subprocess.Popen([*self.py,__file__,"dsh-peer",self.root],env=self.env,
                               stdin=subprocess.DEVNULL)
        try:
            until=time.monotonic()+10
            while not self.cli("status",actor=DS)["ag"]["online"]:
                self.assertIsNone(proc.poll())
                self.assertLess(time.monotonic(),until)
                time.sleep(.05)
            rc=self.cli("reply",mid,"审阅 & 100%","--id",rid,"--handoff",
                        '{"result":"received"}',actor=DS)
            self.assertEqual((rc['state'],rc['reply_to']),('accepted',mid))
            self.assertEqual((self.home/"seen").read_text(),rid)
            reply=self.cli('receipt',mid,'--reply-id',rid,actor=AG)
            self.assertEqual(reply['reply_check']['result'],'matched')
            self.assertEqual(reply['receipts'][0]['handoff']['task'],'probe')
        finally:
            proc.terminate()
            proc.wait(timeout=6)
        self.cli("link","revoke",DS,AG,actor=AG)
        self.link_dsh()
        self.assertEqual(self.cli("reply",mid,"old","--dry-run",actor=DS,fail=True)["code"],"LINK_CHANGED")

    def test_dsh_wait_timeout_and_stale_waiter(self):
        self.setup('install','--host','ag','--host','dsh','--apply')
        self.link_dsh()
        child=self.waiting(3)
        self.cli("link","pause",DS,AG,actor=AG)
        self.assertEqual(self.cli("send",DS,"blocked",actor=AG,fail=True)["code"],"LINK_PAUSED")
        self.link_dsh()
        self.cli("send",DS,"stale",actor=AG,fail=True)
        out,err=child.communicate(timeout=7)
        self.assertNotEqual(child.returncode,0)
        self.assertEqual(out,b"")
        self.assertIn(b'timed out',err)
        self.cli("receive","--from",AG,"--timeout","1",actor=DS,fail=True)
        self.assertEqual(self.cli("send",DS,"expired",actor=AG,fail=True)["code"],"RECEIVER_UNAVAILABLE")

    def test_dsh_windows_boundaries(self):
        from unittest.mock import patch
        import hrelay
        if local.WINDOWS:
            self.setup("install","--host","dsh",fail=True)
            self.setup("install","--host","ag","--apply")
            self.cli("receive","--from",AG,"--timeout","1",actor=DS,fail=True)
            self.assertEqual(self.cli("status",actor=DS)["dsh"]["transport"],"not-selected")
            self.setup("install","--host","dsh","--apply")
            self.cli("receive","--from",CX,"--timeout","1",actor=DS,fail=True)
            self.cli("send",DS,"no","--wake-if-idle","--workspace","lab",actor=AG,fail=True)
        with patch.object(local,"WINDOWS",True), patch.object(local,"SELECTED_HOSTS",{"ag","dsh"}):
            with self.assertRaises(core.RelayError):
                hrelay.send(None,CX.split(":"),DS.split(":"),"forbidden")
            with self.assertRaises(core.RelayError):
                hrelay.send(None,DS.split(":"),AG.split(":"),"forbidden",transport=lambda:None)

    def test_dsh_lost_ack_preserves_original(self):
        from contextlib import closing, nullcontext
        from unittest.mock import patch
        import hrelay, links
        state = self.home/"isolated"
        mid = uuid.uuid4().hex[:24]
        with patch.object(core,"STATE",state), patch.object(hrelay,"STATE",state), \
                patch.object(local,"SELECTED_HOSTS",{"ag","dsh"}), closing(hrelay.connect()) as db:
            pair=[AG,DS]
            plan=links.transition(db,"enable",pair)
            links.transition(db,"enable",pair,plan["confirm"])
            def no_ack(conn, msg, text, parent, meta):
                links.claim(db,msg,AG,DS,parent)
                raise OSError("simulated lost acknowledgment")
            args=(db,tuple(AG.split(":")),tuple(DS.split(":")),"one",mid)
            with patch.object(hrelay.dsh_inbox,"connect_peer",return_value=nullcontext()), \
                    patch.object(hrelay.dsh_inbox,"deliver",side_effect=no_ack) as deliver:
                with self.assertRaises(core.RelayError) as err:
                    hrelay.send(*args)
                self.assertEqual(err.exception.code,'DELIVERY_UNCERTAIN')
                self.assertEqual(hrelay.message(db,mid)['state'],'unknown')
                with self.assertRaises(core.RelayError) as duplicate:
                    hrelay.send(*args)
                self.assertEqual(duplicate.exception.code,'DUPLICATE_ID')
                deliver.assert_called_once()

    def test_pause_after_revoke_invalidates_preview(self):
        import sqlite3, links
        from contextlib import closing
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE messages(mid TEXT PRIMARY KEY)")
            links.install(db)
            pair=[DS,AG]
            links.transition(db,'revoke',pair)
            preview=links.transition(db,'enable',pair)
            stopped=links.transition(db,'pause',list(reversed(pair)))
            self.assertEqual(stopped['state'],'revoked')
            self.assertFalse(stopped['changed'])
            with self.assertRaises(core.RelayError):
                links.transition(db,'enable',pair,preview['confirm'])
            self.assertEqual(links.status(db),[])
            self.assertNotEqual(links.transition(db,'enable',pair)['confirm'],preview['confirm'])

    def test_dsh_reply_eof_check_original(self):
        import hrelay, links
        from contextlib import closing
        from unittest.mock import patch
        state = self.home/"isolated"
        mid,rid=[uuid.uuid4().hex[:24] for _ in range(2)]
        with patch.object(core,"STATE",state),patch.object(hrelay,"STATE",state), \
                patch.object(local,"SELECTED_HOSTS",{"ag","dsh"}),closing(hrelay.connect()) as db:
            opts=[AG,DS]
            links.transition(db,'enable',opts,links.transition(db,'enable',opts)['confirm'])
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(mid,AG,DS,None,'pending',int(time.time())))
            links.bind(db,mid,AG,DS,None,None,links.ticket(db,AG,DS))
            db.commit()
            links.claim(db,mid,AG,DS,None)
            core.save_outcome(db,mid,'delivered')
            ready={'version':core.VERSION,'link':links.PROTOCOL,'agentapi':True,
                   'instance':'temporary','senders':['dsh']}
            with patch.object(hrelay,'rpc',side_effect=[ready,EOFError('lost ACK')]) as rpc:
                args=(db,tuple(DS.split(':')),tuple(AG.split(':')),'ok',rid,mid)
                with self.assertRaises(core.RelayError) as err:
                    hrelay.send(*args)
                self.assertEqual((err.exception.code,err.exception.mid),('DELIVERY_UNCERTAIN',rid))
                self.assertEqual(hrelay.message(db,rid)['state'],'unknown')
                with self.assertRaises(core.RelayError) as dup:
                    hrelay.send(*args)
                self.assertEqual(dup.exception.code,'DUPLICATE_ID')
                self.assertEqual(rpc.call_count,2)

    def install(self):
        args = ["install","--host","codex","--host","ag"]
        plan = self.setup(*args)
        self.assertFalse(self.root.exists())
        got = self.setup(*args,"--apply")
        self.assertEqual(plan["target"], got["target"])
        self.assertEqual(got["version"],core.VERSION)
        self.assertFalse(self.setup(*args,"--apply")["changes"])
        self.assertEqual(self.cli("whoami")["address"],CX)
        self.assertEqual(self.cli("whoami", actor=AG)["address"],AG)
        return self.root/"versions"/got["target"]

    def test_switch_protection(self):
        slot = self.install()
        notice = slot/"skills/harness-relay/LICENSE"
        data = notice.read_bytes()
        notice.write_bytes(b"edited")
        self.setup("doctor",fail=True)
        self.setup("uninstall","--apply",fail=True)
        notice.write_bytes(data)
        with local.lock(self.root,shared=True):
            self.setup("disable","--apply",fail=True)
        self.setup("disable","--apply")
        self.assertEqual(self.setup("doctor")["checks"]["profile"],"disabled")
        self.setup("install","--host","codex","--host","ag","--apply")
        self.assertEqual(self.cli("whoami")["address"],CX)
        self.setup("uninstall","--apply")
        self.assertFalse((self.root/"current").exists())

    def test_local_send_once(self):
        self.install()
        opts = ["link","enable",CX,AG]
        plan = self.cli(*opts)
        self.assertFalse(plan["changed"])
        self.cli(*opts,"--confirm",plan["confirm"])
        mid = uuid.uuid4().hex[:24]
        proc = subprocess.Popen([*self.py,__file__,"peer",self.root],env=self.env,
                                stdin=subprocess.DEVNULL)
        try:
            deadline = time.monotonic()+14
            while not self.cli("status")["ag"]["online"]:
                self.assertIsNone(proc.poll())
                self.assertLess(time.monotonic(),deadline)
                time.sleep(.05)
            self.setup("uninstall","--apply",fail=True)
            args = ["send",AG,"审阅 & 100%","--id",mid]
            self.assertEqual(self.cli(*args)["state"],"accepted")
            self.assertEqual((self.home/"seen").read_text(),mid)
            self.assertEqual(self.cli(*args,fail=True)["code"],"DUPLICATE_ID")
            self.assertEqual(self.cli("receipt",mid)["target"],AG)
            self.assertEqual(self.cli("reply",mid,"ok","--dry-run",actor=AG)["target"],CX)
            self.cli("link","pause",CX,AG)
            self.assertEqual(self.cli("reply",mid,"ok","--dry-run",actor=AG,fail=True)["code"],"LINK_PAUSED")
            self.cli("link","revoke",CX,AG)
        finally:
            proc.terminate()
            proc.wait(timeout=6)
        db = self.root/"var/routes.sqlite3"
        raw = hashlib.sha256(db.read_bytes()).digest()
        self.setup("uninstall","--apply")
        self.assertEqual(hashlib.sha256(db.read_bytes()).digest(),raw)
        self.assertFalse((self.home/".local/share/harness-relay").exists())

    def test_sqlite_uri_is_explicit(self):
        import links
        import sqlite3
        from unittest.mock import patch
        from contextlib import closing
        self.install()
        self.cli("register", "portable")
        self.assertEqual(self.cli("aliases"),{"codex:@portable":CX})
        self.assertFalse((self.root/"var/routes.sqlite3").exists())
        preview=self.cli("link","enable",CX,AG)
        self.cli("link","enable",CX,AG,"--confirm",preview["confirm"])
        self.cli("send",AG,"probe","--dry-run")
        with patch.object(links.sqlite3, "connect", wraps=sqlite3.connect) as connect:
            with closing(links.existing(self.root/"var")) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM aliases").fetchone()[0],0)
            self.assertTrue(connect.call_args.kwargs["uri"])
        self.setup("uninstall","--apply")

    def test_owner_bound_directory(self):
        p = self.home/"private"
        local.private_mkdir(p)
        self.assertTrue(local.owned(p, lambda _: True))
        with (p/"file").open("xb") as out:
            if not local.WINDOWS:
                os.fchmod(out.fileno(), 0o600)
        self.assertTrue(local.owned(p/"file",lambda _: True))
        if local.WINDOWS:
            from unittest.mock import patch
            with patch.object(local.win_native, "ME", "synthetic-other-account"):
                self.assertFalse(local.owned(p,lambda _: True))
                self.assertFalse(local.owned(p/"file",lambda _: True))

    def test_invalid_public_dir(self):
        self.root.mkdir(mode=0o755)
        if local.WINDOWS:
            # The test may already inherit a private ACL. Never weaken an ACL for a test.
            if local.owned(self.root, lambda _:True):
                (self.root/"outside").write_text("keep")
        else:
            self.root.chmod(0o755)
        self.setup("install","--host","codex","--apply",fail=True)
        self.assertFalse((self.root/"current").exists())


if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1] in ("peer","dsh-peer"):
        receiver(sys.argv[2],DS if sys.argv[1]=="dsh-peer" else CX)
    else:
        unittest.main(verbosity=2)
