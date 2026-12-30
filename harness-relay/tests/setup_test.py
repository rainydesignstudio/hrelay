"""Setup acceptance in disposable profiles. No real host or external delivery."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import shutil
import shlex
import sqlite3
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest

PKG = Path(__file__).resolve().parents[1]
OLD = os.getenv("HRELAY_TEST_014_ARCHIVE")


BASELINE = os.getenv("HRELAY_TEST_0261_DIR")
DIRECT = os.getenv("HRELAY_TEST_0270_DIR")


class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "my root"
        self.env = {"HOME":str(self.home), "PATH":"/usr/bin:/bin",
                    "LANG":"en_US.UTF-8", "TMPDIR":"/tmp"}
        self.cli = self.root/"current/bin/hrelay"

    def cmd(self, *args, fail=False, pkg=PKG, exe=sys.executable):
        p=subprocess.run([exe,"-IB",str(pkg/"setup.py"),*map(str,args),
                          "--root",str(self.root),"--json"],env=self.env,
                         capture_output=True,text=True,timeout=12)
        self.assertEqual(bool(p.returncode),fail,(args,p.stdout[:500],p.stderr[:500]))
        data=json.loads(p.stdout)
        self.assertEqual(data["ok"],not fail)
        return data

    def install(self,*extra):
        return self.cmd("install","--host","codex",*extra,"--apply")

    @unittest.skipUnless(BASELINE, "provide verified HRELAY_TEST_0261_DIR")
    def test_link_baseline_upgrade(self):
        old = self.cmd("install", "--host", "codex", "--host", "ag", "--apply", pkg=Path(BASELINE))
        self.assertEqual(old["version"], "0.2.6.1")
        self.assertEqual(self.cmd("doctor")["version"], old["version"])
        self.cmd("install", "--host", "codex", "--apply", fail=True)
        plan = self.cmd("upgrade")
        self.assertEqual((plan["previous_version"], plan["previous"]), (old["version"], old["target"]))
        self.assertEqual(plan["hosts"], ["ag", "codex"])
        notice = self.root/"current/skills/harness-relay/LICENSE"
        saved = notice.read_bytes()
        notice.write_bytes(b"edited")
        self.cmd("upgrade", "--apply", fail=True)
        self.assertFalse((self.root/"versions"/plan["target"]).exists())
        notice.write_bytes(saved)
        self.assertEqual(self.cmd("upgrade", "--apply")["target"], plan["target"])
        self.assertFalse(self.cmd("upgrade", "--apply")["changes"])
        active = self.root/"current"
        for args in ((), ("--apply",)):
            error = self.cmd("rollback", *args, fail=True)["error"]
            self.assertIn("direct compatible Link predecessor", error)
            self.assertEqual(active.resolve().name, plan["target"])

    @unittest.skipUnless(DIRECT, "provide verified HRELAY_TEST_0270_DIR")
    def test_direct_rollback_preserves_live_state(self):
        old = self.cmd("install","--host","ag","--host","codex","--apply",pkg=Path(DIRECT))
        self.assertEqual(old["version"], "0.2.7.0")
        before = old["target"]
        ends = ["codex:11111111-1111-4111-a111-111111111111",
                "ag:22222222-2222-4222-b222-222222222222"]
        def link(*args):
            return json.loads(subprocess.check_output([self.cli,"link",*args],env=self.env))
        token = link("enable",*ends)["confirm"]
        link("enable",*ends,"--confirm",token)
        active = self.root/"current"
        db = self.root/"var/routes.sqlite3"
        upgrade = self.cmd("upgrade","--apply")
        self.assertEqual(link("status")[0]["state"], "enabled")
        for change, expected in (("pause","paused"),("revoke",None)):
            link(change,*ends)
            raw = db.read_bytes()
            plan = self.cmd("rollback")
            self.assertEqual(plan["target"],before)
            self.assertEqual(active.resolve().name,upgrade["target"])
            self.assertEqual(db.read_bytes(),raw)
            self.assertEqual(self.cmd("rollback","--apply")["target"],before)
            self.assertEqual(active.resolve().name,before)
            self.assertEqual(db.read_bytes(),raw)
            self.assertEqual([x["state"] for x in link("status")],[expected] if expected else [])
            self.cmd("rollback","--apply",fail=True)
            self.assertEqual(self.cmd("upgrade","--apply")["target"],upgrade["target"])
            self.assertEqual(db.read_bytes(),raw)
        self.assertNotEqual(link("enable",*ends)["confirm"],token)
        self.cmd("rollback","--apply")
        self.cmd("uninstall","--apply")
        self.assertFalse(active.exists())
        self.assertTrue(db.exists())

    @unittest.skipUnless(DIRECT, "provide verified HRELAY_TEST_0270_DIR")
    def test_rollback_fail_closed_and_resume(self):
        prior = self.cmd("install","--host","codex","--apply",pkg=Path(DIRECT))
        active = self.root/"current"
        prev = active.resolve()
        self.cmd("upgrade","--apply")
        cur = os.readlink(active)
        tmp = self.root/".switch"
        db = self.root/"var/routes.sqlite3"
        subprocess.check_call([self.cli,"register","fixture"],env=dict(self.env,
            CODEX_THREAD_ID="11111111-1111-4111-a111-111111111111"), stdout=subprocess.DEVNULL)
        def refuse():
            saved = db.read_bytes()
            for args in ([],["--apply"]):
                self.cmd("rollback",*args,fail=True)
                self.assertEqual(os.readlink(active),cur)
                self.assertEqual(db.read_bytes(),saved)
        for f in [prev/"bin/hrelay",prev/"skills/harness-relay/LICENSE",
                  prev/"skills/harness-relay/scripts/links.py",prev/"receipt.json"]:
            raw, mode = f.read_bytes(), f.stat().st_mode & 0o777
            f.write_bytes(raw+b"x")
            refuse()
            f.unlink()
            refuse()
            f.write_bytes(raw)
            f.chmod(mode)
        with closing(sqlite3.connect(db)) as con:
            for state in ("pending","unknown"):
                with con:
                    con.execute("INSERT OR REPLACE INTO messages VALUES (?,?,?,?,?,?)",
                                ("0"*24,"a","b",None,state,int(time.time())))
                refuse()
            with con:
                con.execute("DELETE FROM messages")
        tmp.symlink_to(cur)
        refuse()
        tmp.unlink()
        tmp.symlink_to("versions/"+prior["target"])
        self.cmd("rollback","--apply")
        self.assertEqual(active.resolve(),prev)
        self.assertFalse(tmp.is_symlink())

    @unittest.skipUnless(DIRECT, "provide verified HRELAY_TEST_0270_DIR")
    def test_rollback_never_silently_restores_a_peer(self):
        self.cmd("install","--host","codex","--apply",pkg=Path(DIRECT))
        self.cmd("upgrade","--apply")
        link = self.root/"current"
        expected = os.readlink(link)
        folder = self.root/"var/peer"
        folder.mkdir(mode=0o700,parents=True)
        (self.root/"var").chmod(0o700)
        path = folder/"peer.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE binding(state)")
            db.execute("INSERT INTO binding VALUES ('enabled')")
            db.execute("CREATE TABLE records(state)")
        path.chmod(0o600)
        for op in ["rollback","disable","uninstall"]:
            self.cmd(op,"--apply",fail=True)
            self.assertEqual(os.readlink(link),expected)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE binding SET state='revoked'")
            db.execute("INSERT INTO records VALUES ('unknown')")
        self.cmd("rollback","--apply",fail=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE records SET state='accepted'")
        before=path.read_bytes()
        self.cmd("rollback","--apply")
        self.cmd("upgrade","--apply")
        self.assertEqual(path.read_bytes(),before)

    def test_readonly(self):
        self.assertEqual(self.cmd("doctor")["checks"]["mcp"],"unbound")
        self.assertTrue(self.cmd("install","--host","ag")["changes"])
        self.cmd("doctor","--apply",fail=True)
        self.cmd("install",fail=True)
        self.assertEqual(list(self.home.iterdir()),[])

    def test_install_access_does_not_imply_command_permission(self):
        # The observed composer label and turn snapshot referred to different times.
        started = int(time.time())
        self.env.update(DISPLAYED_ACCESS="Full access", PRIOR_TURN_MODE="read-only")
        info = self.cmd("doctor")["checks"]
        self.assertTrue(info["target_writable"])
        limit = info["execution"]
        self.assertEqual(limit["target"],str(self.home))
        self.assertEqual(limit["source"],"doctor/os.access")
        self.assertTrue(started <= limit["observed_at"] <= int(time.time()))
        for k in ("command_approval","turn_permissions"):
            self.assertEqual(limit[k],"unknown")
        self.assertEqual(list(self.home.iterdir()),[])

    def test_paths_and_idempotence(self):
        venv=self.home/"custom interpreter"
        subprocess.run([sys.executable,"-IB","-m","venv","--without-pip",venv],check=True)
        exe=venv/"bin/python3"
        for _ in range(2):
            reply=self.cmd("install","--host","codex","--apply",exe=exe)
        self.assertFalse(reply["changes"])
        self.assertIn(str(exe),self.cli.read_text())
        self.assertEqual(subprocess.check_output([self.cli,"--version"],env=self.env,text=True).strip(),"0.2.7.1")
        self.assertEqual((self.root/"current/skills/harness-relay/LICENSE").read_bytes(),
                         (PKG/"LICENSE").read_bytes())
        self.assertFalse((self.root/"var").exists())
        self.assertFalse((self.root/"current/connect/sidecar.json").exists())

    def test_host_selection(self):
        self.install()
        r=self.install("--host","ag","--host","dsh")
        self.assertEqual(r["hosts"],["ag","codex","dsh"])
        for file in ("sidecar.json","dsh.json","mcp.json"):
            self.assertTrue((self.root/"current/connect"/file).is_file())
        self.assertFalse((self.home/".gemini").exists())
        self.assertEqual(self.cmd("doctor")["checks"]["ag_receiver"],"offline")
        self.assertFalse((self.root/"var").exists())

    def test_restart_managed_receiver_offline_and_exclusive(self):
        """Use the real installed entry points with a local synthetic agentapi sink."""
        self.install('--host','ag')
        receiver=self.cli.with_name('hrelay-ag')
        link=self.root/'current'
        skill=link/'skills/harness-relay/SKILL.md'
        registry=link/'connect/sidecar.json'
        fixed=(os.readlink(link),skill.read_bytes(),registry.read_bytes())
        uid='11111111-1111-4111-a111-111111111111'
        peer='ag:'+uid
        sender='22222222-2222-4222-b222-222222222222'
        mid,rid='5'*24,'6'*24
        fake=self.home/'.gemini/antigravity/bin/agentapi'
        fake.parent.mkdir(parents=True)
        sink=self.home/'synthetic.py'
        sink.write_text("""import json, sys
from pathlib import Path
assert len(sys.argv)==4 and sys.argv[1]=='send-message'
packet=json.loads(sys.argv[-1].splitlines()[1])
assert packet['recipient']=='ag:'+sys.argv[-2]
with (Path.home()/'captured').open('a') as f:
    f.write(packet['id']+'\\n')
""")
        self.env['PATH']=str(fake.parent)+':'+self.env['PATH']
        fake.write_text('#!/bin/sh\nexec '+shlex.join([sys.executable,'-IB',str(sink)])+' "$@"\n')
        fake.chmod(0o700)
        sock=self.root/'var/ag.sock'
        db=self.root/'var/routes.sqlite3'
        def cli(*args,ag=False,fail=False):
            ident={'ANTIGRAVITY_CONVERSATION_ID':uid} if ag else {'CODEX_THREAD_ID':sender}
            p=subprocess.run([self.cli,*args],env={**self.env,**ident},
                             text=True,capture_output=True,timeout=8)
            self.assertEqual(p.returncode,int(fail),p.stderr)
            return json.loads(p.stderr if fail else p.stdout)
        def stop(proc):
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=4)
        def start():
            p=subprocess.Popen([receiver],env=self.env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.addCleanup(stop,p)
            deadline=time.monotonic()+4
            while not sock.exists() or not cli('status')['ag']['online']:
                self.assertIsNone(p.poll())
                self.assertLess(time.monotonic(),deadline)
                time.sleep(.02)
            return p
        self.assertFalse(cli('status')['ag']['online'])
        self.assertEqual(self.cmd('doctor')['checks']['ag_receiver'],'offline')
        first=start()
        self.assertEqual(self.cmd('doctor')['checks']['ag_receiver'],'ready')
        cli('register','lab',ag=True)
        opts=('link','enable','ag:@lab','codex:'+sender)
        cli(*opts,'--confirm',cli(*opts)['confirm'])
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute('INSERT INTO messages VALUES (?,?,?,?,?,?)',
                         (mid,peer,'codex:'+sender,None,'accepted',int(time.time())))
            conn.execute('INSERT INTO link_messages SELECT ?,generation,revision,NULL,1 FROM links',(mid,))
        original=cli('receipt',mid)
        aliases=cli('aliases')
        self.assertEqual(aliases,{'ag:@lab':peer})
        stop(first)
        self.assertFalse(sock.exists())
        self.assertEqual(cli('aliases'),aliases)
        self.assertEqual(cli('receipt',mid),original)
        fail=cli('reply',mid,'sample','--id',rid,fail=True)
        self.assertEqual((fail['code'],fail['id']),('RECEIVER_UNAVAILABLE',rid))
        self.assertFalse((self.home/'captured').exists())
        self.assertEqual(cli('receipt',rid,fail=True)['code'],'RECEIPT_NOT_FOUND')
        second=start()
        collision=subprocess.run([receiver],env=self.env,capture_output=True,timeout=4)
        self.assertNotEqual(collision.returncode,0)
        self.assertTrue(cli('status')['ag']['online'])
        self.assertEqual(cli('resolve','ag:@lab')['address'],peer)
        self.assertEqual(cli('receipt',mid),original)
        self.assertFalse((self.home/'captured').exists())
        # A new explicit call after proven preflight failure; restart itself did nothing.
        self.assertEqual(cli('reply',mid,'sample','--id',rid)['state'],'accepted')
        stop(second)
        self.assertEqual(cli('receipt',mid)['replies'],[rid])
        third=start()
        self.assertEqual(cli('aliases'),aliases)
        self.assertEqual(cli('receipt',mid,'--reply-id',rid)['reply_check']['result'],'matched')
        self.assertEqual(cli('reply',mid,'sample','--id',rid,fail=True)['code'],'DUPLICATE_ID')
        stop(third)
        self.assertEqual((self.home/'captured').read_text().splitlines(),[rid])
        self.assertEqual(fixed,(os.readlink(link),skill.read_bytes(),registry.read_bytes()))
        self.assertFalse(sock.exists())

    def test_legacy_receiver_and_redaction(self):
        self.install("--host","ag")
        state=self.root/"var"
        state.mkdir(mode=0o700)
        path=state/"ag.sock"
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(path))
            path.chmod(0o600)
            sock.listen(1)
            sock.settimeout(5)
            seen=[]
            def consume():
                with sock.accept()[0] as client:
                    seen.append(json.loads(client.recv(1000)))
                    client.sendall(b'{"online":true,"secret":"unreported"}\n')
            t=threading.Thread(target=consume,daemon=True)
            t.start()
            data=self.cmd("doctor")
            t.join(6)
            self.assertEqual(seen,[{"op":"status"}])
            self.assertEqual(data["checks"]["ag_receiver"],"outdated")
            self.assertNotIn("unreported",json.dumps(data))
            self.cmd("uninstall","--apply",fail=True)
        self.assertFalse((state/"routes.sqlite3").exists())

    def test_mcp_busy_then_disable(self):
        self.install()
        args=json.loads((self.root/"current/connect/mcp.json").read_bytes())
        p=subprocess.Popen([args["command"],*args["args"]],env=self.env,
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        try:
            def rpc(i,method,params):
                p.stdin.write(json.dumps(dict(jsonrpc="2.0",id=i,method=method,params=params))+"\n")
                p.stdin.flush()
                return json.loads(p.stdout.readline())["result"]
            got=rpc(1,'initialize',{'protocolVersion':'2025-11-25','clientInfo':{'name':'test','version':'1'},'capabilities':{}})
            self.assertEqual(got["serverInfo"]["version"],"0.2.7.1")
            p.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            result=rpc(2,'tools/call',{'name':'whoami','arguments':{}})
            self.assertFalse(json.loads(result['content'][0]['text'])['verified'])
            self.cmd("disable","--apply",fail=True)
            self.assertTrue(self.cli.exists())
        finally:
            p.stdin.close()
            p.wait(timeout=6)
            p.stdout.close()
        self.cmd("disable","--apply")
        self.assertFalse(self.cli.exists())
        self.assertFalse(self.cmd("disable","--apply")["changes"])
        self.assertNotEqual(subprocess.run([self.root/"disabled/bin/hrelay","--version"],
                                           capture_output=True,env=self.env).returncode,0)
        self.install()
        self.assertTrue(self.cli.is_file())

    def test_keep_user_files_and_state(self):
        self.install()
        slot=(self.root/"current").resolve()
        notice=slot/"skills/harness-relay/LICENSE"
        original=(PKG/"LICENSE").read_bytes()
        notice.write_bytes(b"edited")
        self.cmd("uninstall","--apply",fail=True)
        self.assertEqual(notice.read_bytes(),b"edited")
        notice.unlink()
        self.cmd("uninstall","--apply",fail=True)
        self.assertTrue(self.cli.exists())
        notice.write_bytes(original)
        notice.chmod(0o600)
        extra=slot/"notes"
        changed=slot/"skills/harness-relay/README.md"
        extra.write_text("mine"); changed.write_text("personal")
        var=self.root/"var"
        var.mkdir(mode=0o700)
        saved=var/"routes.sqlite3";saved.write_bytes(b"do not open")
        self.cmd("install","--host","ag","--apply",fail=True)
        self.cmd("doctor",fail=True)
        plan=self.cmd("uninstall")
        self.assertTrue(self.cli.exists())
        self.assertTrue(plan['kept'])
        self.cmd("uninstall","--apply")
        self.assertEqual([extra.read_text(),changed.read_text()],["mine","personal"])
        self.assertEqual(notice.read_bytes(),original)
        self.assertEqual(saved.read_bytes(),b"do not open")
        self.assertFalse(self.cli.exists())
        self.assertFalse((slot/"bin/hrelay").exists())

    def test_synthetic_cli_isolation_and_uninstall(self):
        self.install()
        env=dict(self.env,CODEX_THREAD_ID="1"*8+"-1111-1111-1111-"+"1"*12)
        subprocess.run([self.cli,"register","synthetic"],check=True,capture_output=True,env=env)
        db=self.root/"var/routes.sqlite3"
        before=db.read_bytes()
        self.assertFalse((self.home/".local/share/harness-relay").exists())
        self.cmd("uninstall","--apply")
        self.assertEqual(db.read_bytes(),before)
        self.assertFalse(self.cmd("uninstall","--apply")["changes"])
        self.assertFalse(list((self.root/"versions").glob("*/skills/harness-relay/LICENSE")))
        self.assertFalse((self.root/"current").exists())

    def test_link_uninstall_never_regrants(self):
        self.install('--host','ag')
        ends=['ag:'+'1'*8+'-1111-4111-a111-'+'1'*12,'codex:'+'2'*8+'-2222-4222-a222-'+'2'*12]
        def cmd(*args):
            return json.loads(subprocess.check_output([self.cli,'link',*args],env=self.env))
        tok=cmd('enable',*ends)['confirm']
        cmd('enable',*ends,'--confirm',tok)
        self.assertEqual(cmd('status')[0]['state'],'enabled')
        self.cmd('disable','--apply')
        self.install('--host','ag')
        self.assertEqual(cmd('status')[0]['state'],'enabled')
        self.assertTrue(any('revoke' in x for x in self.cmd('uninstall')['changes']))
        self.cmd('uninstall','--apply')
        self.install('--host','ag')
        self.assertEqual(cmd('status'),[])
        self.assertNotEqual(cmd('enable',*ends)['confirm'],tok)

    def test_unmanaged_and_unsafe_paths(self):
        self.root.mkdir(mode=0o700)
        user=self.root/"notes"
        user.write_text("private")
        self.cmd("install","--host","ag","--apply",fail=True)
        self.assertEqual(user.read_text(),"private")
        user.unlink()
        (self.root/"current").symlink_to(self.home)
        self.cmd("uninstall","--apply",fail=True)
        self.assertTrue((self.root/"current").is_symlink())

    def test_reject_links_and_receipt_tamper(self):
        self.install()
        root=(self.root/"current").resolve()
        ref=root/"receipt.json"; old=ref.read_bytes()
        ref.write_text("{}")
        self.cmd("uninstall","--apply",fail=True)
        ref.write_bytes(old)
        outside=self.home/"user"
        outside.write_text("unchanged")
        self.cli.unlink()
        self.cli.symlink_to(outside)
        self.cmd("uninstall","--apply",fail=True)
        self.assertEqual(outside.read_text(),"unchanged")

    def test_tamper_missing_mode_and_private(self):
        p=self.home/"package"
        shutil.copytree(PKG,p)
        readme=p/"README.md"; original=readme.read_bytes()
        readme.write_bytes(b"oops")
        self.cmd("verify",pkg=p,fail=True)
        readme.unlink()
        self.cmd("verify",pkg=p,fail=True)
        readme.write_bytes(original)
        (p/"scripts/hrelay.py").chmod(0o600)
        self.cmd("verify",pkg=p,fail=True)
        (p/"scripts/hrelay.py").chmod(0o700)
        self.cmd("verify",pkg=p)
        (p/"routes.sqlite3").write_bytes(b"test")
        self.cmd("verify",pkg=p,fail=True)

    def test_untrusted_archive(self):
        archive=self.home/"bad.tar.gz"
        for k,kind in (("../../outside",tarfile.REGTYPE),("README.md",tarfile.SYMTYPE),
                       ("config.json",tarfile.REGTYPE),("README.md",tarfile.REGTYPE)):
            with tarfile.open(archive,"w:gz") as tf:
                for _ in range(2):
                    m=tarfile.TarInfo("harness-relay/"+k)
                    m.type=kind
                    tf.addfile(m,io.BytesIO())
            self.cmd("install","--host","codex","--archive",archive,"--apply",fail=True)
            self.assertFalse(self.root.exists())
            self.assertFalse((self.home/"outside").exists())

    def test_short_paths_and_missing_hosts(self):
        self.root=self.home/("x"*80)
        d=self.cmd("doctor","--host","ag")
        self.assertEqual(d["checks"]["ag"],"not-found")
        self.assertTrue(any("shorter" in s for s in d["warnings"]))
        self.cmd("install","--host","dsh","--apply",fail=True)
        self.assertFalse(self.root.exists())

    def test_interrupted_activation(self):
        prior=self.install()
        new=self.cmd("install","--host","ag")['target']
        (self.root/".switch").symlink_to("versions/"+new)
        self.assertEqual(os.readlink(self.root/"current"),"versions/"+prior['target'])
        self.cmd("install","--host","dsh","--apply",fail=True)
        self.install("--host","ag")
        self.assertEqual(os.readlink(self.root/"current"),"versions/"+new)

    @unittest.skipUnless(OLD, "set HRELAY_TEST_014_ARCHIVE to the approved 0.1.4.0 tarball")
    def test_real_previous_upgrade_interrupt_revert(self):
        old=self.install("--archive",OLD)
        self.assertEqual(old["version"],"0.1.4.0")
        self.assertEqual((self.root/"current/runtime.py.LICENSE").read_bytes(),
                         (PKG/"LICENSE").read_bytes())
        self.assertFalse((self.root/"current/skills/harness-relay/LICENSE").exists())
        def version():
            return subprocess.check_output([self.cli,"--version"],text=True,env=self.env).strip()
        self.assertEqual(version(),"0.1.4.0")
        state=self.root/"var"; state.mkdir(mode=0o700)
        sentinel=state/"routes.sqlite3";sentinel.write_bytes(b"prior state")
        new=self.cmd("upgrade")["target"]
        (self.root/".switch").symlink_to("versions/"+new)
        self.assertEqual(version(),"0.1.4.0")
        self.cmd("upgrade","--apply")
        self.assertEqual(version(),"0.2.7.1")
        self.assertFalse(self.cmd("upgrade","--apply")["changes"])
        self.assertIn("Link",self.cmd("rollback","--apply",fail=True)["error"])
        self.assertEqual(version(),"0.2.7.1")
        self.assertEqual(sentinel.read_bytes(),b"prior state")
        self.assertEqual(os.readlink(self.root/"current"),"versions/"+new)
        self.cmd("uninstall","--apply")
        self.assertEqual(sentinel.read_bytes(),b"prior state")
        self.assertFalse(self.cli.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
