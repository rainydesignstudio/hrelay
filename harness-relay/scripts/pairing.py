"""Explicit two-installation consent. This store never inherits local Links."""
import argparse
import sys
import contextlib
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import stat
import subprocess
import time

import local_platform as local
import relay_core as core
from relay_core import require, RelayError


def nonce():
    return secrets.token_hex(16)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True,
                                     separators=(",", ":")).encode("ascii")).hexdigest()


def fingerprint(pem):
    require(isinstance(pem, str) and len(pem) <= 8192 and
            re.fullmatch(r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE-----\n?", pem),
            "expected one public certificate")
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def check_address(role, value):
    host, sep, uid = value.partition(":") if isinstance(value, str) else ("", "", "")
    require(sep and host == role and core.valid_for(host, uid), "expected full local seat address")


def check_ip(ip):
    require(isinstance(ip, str), "expected a local IPv4 address")
    addr = ipaddress.IPv4Address(ip)
    require(addr.is_loopback or any(addr in ipaddress.IPv4Network(cidr)
                                   for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")),
            "only explicit LAN or loopback addresses are permitted")
    return addr


def installation(home):
    st = home.stat()
    account = local.win_native.ME if local.WINDOWS else os.getuid()
    return digest([str(home.resolve()),account,st.st_dev,st.st_ino])


def check_offer(row, role):
    require(isinstance(row, dict) and set(row) == {"instance","address","workspace","ip","cert","sha256","install"},
            "incomplete public offer")
    require(isinstance(row["instance"],str) and re.fullmatch("[0-9a-f]{32}",row["instance"]),
            "invalid instance")
    check_address(role, row["address"])
    require(isinstance(row["install"], str) and re.fullmatch("[a-f0-9]{64}",row["install"]),
            "invalid installation")
    check_ip(row["ip"])
    ws = row["workspace"]
    require(isinstance(ws, str) and 0 < len(ws) <= 2048 and ws.isprintable(),
            "invalid workspace")
    require(fingerprint(row["cert"]) == row["sha256"], "certificate fingerprint mismatch")


def validate(plan):
    require(isinstance(plan, dict) and set(plan) == {
        "codex","ag","port","revision","expires","protocol","direction"},
        "expected both offers, port, revision, expiry, protocol and direction")
    for role in ("codex","ag"):
        check_offer(plan[role], role)
    a,b = plan["codex"],plan["ag"]
    require(a["instance"] != b["instance"] and a["sha256"] != b["sha256"],
            "identities must be independent")
    require(check_ip(a["ip"]).is_loopback == check_ip(b["ip"]).is_loopback,
            "do not mix LAN with loopback")
    require(plan["direction"] == "duplex" and plan["protocol"] == "hrelay-peer-1"
            and type(plan["port"]) is int and 1024 <= plan["port"] <= 65535
            and type(plan["revision"]) is int and plan["revision"] > 0
            and type(plan["expires"]) is int and plan["expires"] > time.time(), "invalid or expired plan")


def generation(plan):
    return digest([plan["codex"],plan["ag"]])


def show(plan):
    return {k: ({field:v for field,v in val.items() if field != "cert"}
                if k in ("codex","ag") else val) for k,val in plan.items()}


def db_connect(path, create=False):
    if not create or os.path.lexists(path):
        require(local.owned(path,stat.S_ISREG), "unsafe or missing pairing ledger")
    db = sqlite3.connect(path.as_uri() + ("?mode=rwc" if create else "?mode=rw"),
                         uri=True, timeout=3, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA synchronous=FULL")
    return db


class Pair:
    def __init__(self, home, create=False):
        self.home = Path(home)
        self.path = self.home/"peer.sqlite3"
        if create:
            os.umask(0o077)
            if not os.path.lexists(self.home):
                local.private_mkdir(self.home)
            elif not os.path.lexists(self.path):
                require(not any(self.home.iterdir()), "incomplete peer profile")
        require(local.owned(self.home,stat.S_ISDIR), "unsafe pairing directory")
        if create:
            with contextlib.closing(db_connect(self.path, True)) as db:
                db.executescript("""
                CREATE TABLE IF NOT EXISTS binding(
                    id INTEGER PRIMARY KEY CHECK(id=1), role TEXT, offer TEXT,
                    plan TEXT, state TEXT, token TEXT, confirmed INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS retired(fingerprint TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS records(
                    mid TEXT PRIMARY KEY, generation TEXT NOT NULL, binding TEXT NOT NULL,
                    outgoing INTEGER NOT NULL, parent TEXT, state TEXT NOT NULL, ts INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS by_parent ON records(parent);
                """)

    @contextlib.contextmanager
    def transaction(self):
        with contextlib.closing(db_connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    def identity(self, role, address, workspace, ip, openssl):
        """Generate only on explicit request. No private material in offers."""
        check_address(role,address)
        check_ip(ip)
        require(openssl.is_absolute() and openssl.is_file(), "choose the trusted OpenSSL executable")
        require(workspace.is_absolute() and workspace.is_dir(), "missing workspace")
        with self.transaction() as db:
            row = db.execute("SELECT * FROM binding").fetchone()
            require(not row or row["state"] == "revoked", "revoke before generating a new identity")
            instance = nonce()
            key = self.home/(instance+".key")
            cert = self.home/(instance+".pem")
            require(not os.path.lexists(key) and not os.path.lexists(cert), "existing identity")
            name = instance + ".invalid"
            try:
                subprocess.run([str(openssl),"req","-x509","-newkey","ec","-pkeyopt",
                                "ec_paramgen_curve:prime256v1","-nodes","-days","30",
                                "-subj","/CN="+name,"-addext","subjectAltName=DNS:"+name,
                                "-addext","basicConstraints=critical,CA:FALSE",
                                "-addext","extendedKeyUsage=serverAuth,clientAuth",
                                "-keyout",str(key),"-out",str(cert)],check=True,timeout=20,
                               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
                require(local.owned(key,stat.S_ISREG), "private key permissions")
                pem=cert.read_text(encoding="ascii")
                offer=dict(instance=instance,install=installation(self.home),address=address,workspace=str(workspace.resolve()),ip=ip,
                           cert=pem,sha256=fingerprint(pem))
                check_offer(offer,role)
                db.execute("INSERT OR REPLACE INTO binding VALUES(1,?,?,NULL,'off',?,0)",
                           (role,json.dumps(offer),nonce()))
                return offer
            except Exception:
                for path in (key,cert):
                    path.unlink(missing_ok=True)
                raise

    def current(self, db, live=False, expected=None):
        row = db.execute("SELECT * FROM binding").fetchone()
        require(row is not None, "initialize this endpoint")
        info = dict(row)
        info["offer"] = json.loads(info["offer"])
        info["plan"] = json.loads(info["plan"]) if info["plan"] else None
        if live:
            require(info["state"] == "enabled", "pair not enabled")
            validate(info["plan"])
            require(info["plan"][info["role"]] == info["offer"] and
                    info["offer"]["install"] == installation(self.home), "local identity changed")
            require(expected is None or expected == digest(info["plan"]), "binding changed")
        return info

    def status(self):
        with self.transaction() as db:
            info = self.current(db)
            plan = info["plan"]
            return dict(state=info["state"],peerStopConfirmed=bool(info["confirmed"]),
                        plan=show(plan) if plan else None,local=info["offer"]["address"],
                        expired=bool(plan and plan["expires"] <= time.time()),
                        generation=generation(plan) if plan else None)

    def offer(self):
        with self.transaction() as db:
            return self.current(db)["offer"]

    def propose(self, other, port, expires):
        with self.transaction() as db:
            info = self.current(db)
            require(info["state"] in ("off", "paused"), "pause or revoke the active pair first")
            prior=info["plan"]
            remote="ag" if info["role"]=="codex" else "codex"
            plan={info["role"]:info["offer"],remote:other,"port":port,"expires":expires,
                  "revision":prior["revision"]+1 if prior else 1,
                  "direction":"duplex","protocol":"hrelay-peer-1"}
            validate(plan)
            return plan

    def enable(self, plan, approval=None):
        validate(plan)
        with self.transaction() as db:
            info = self.current(db)
            role = info["role"]
            other = "ag" if role=="codex" else "codex"
            require(info["state"] in ("off","paused"), "pair already enabled or retired")
            require(plan[role] == info["offer"] and plan[role]["install"] == installation(self.home), "not this installation")
            require(not db.execute("SELECT 1 FROM retired WHERE fingerprint=?",
                                   (plan[other]["sha256"],)).fetchone(), "retired peer")
            old = info["plan"]
            if old:
                require(generation(plan)==generation(old) and plan["revision"]==old["revision"]+1
                        and plan["port"]==old["port"] and plan["expires"]==old["expires"],
                        "resume requires the next revision of the same pair")
            else:
                require(plan["revision"]==1, "new pair requires revision 1")
            token = digest([str(self.home),info["token"],plan])
            if approval is None:
                return dict(preview=show(plan),generation=generation(plan),confirm=token,
                            warning="Verify both certificates independently. Archived seats may wake and consume quota.",
                            changed=False)
            require(approval==token, "stale preview")
            require(Path(info["offer"]["workspace"]).is_dir(), "workspace is no longer available")
            self.context(dict(info,plan=plan))
            db.execute("UPDATE binding SET state='enabled',plan=?,token=?,confirmed=0",
                       (json.dumps(plan),nonce()))
        return dict(state="enabled",localOnly=True,transport="not-tested")

    def stop(self, revoke=False, expected=None, peer=False):
        with self.transaction() as db:
            info = self.current(db)
            plan = info["plan"]
            require(expected is None or (plan and expected==digest(plan)), "wrong stop generation")
            requested = "revoked" if revoke else "paused"
            revoke = revoke or info["state"]=="revoked" or plan is None
            target = "revoked" if revoke else "paused"
            if revoke and plan:
                for side in ("codex","ag"):
                    db.execute("INSERT OR IGNORE INTO retired VALUES(?)",(plan[side]["sha256"],))
            confirmed = (peer and target == requested) or (target == info["state"] and bool(info["confirmed"]))
            db.execute("UPDATE binding SET state=?,token=?,confirmed=?",
                       (target,nonce(),int(confirmed)))
            instance = info["offer"]["instance"]
        if revoke:
            for suffix in (".key",".pem"):
                (self.home/(instance+suffix)).unlink(missing_ok=True)
        return dict(state=target,local=True,peerConfirmed=bool(confirmed))

    def acknowledge(self, expected, state):
        with self.transaction() as db:
            info = self.current(db)
            if info["plan"] and digest(info["plan"])==expected and info["state"]==state:
                db.execute("UPDATE binding SET confirmed=1")

    def context(self, info):
        role = info["role"]
        mine = info["offer"]["instance"]
        other = info["plan"]["ag" if role=="codex" else "codex"]
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if role=="codex" else ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version=ssl.TLSVersion.TLSv1_3
        ctx.verify_mode=ssl.CERT_REQUIRED
        ctx.options |= ssl.OP_NO_TICKET
        if role=="codex":
            ctx.num_tickets=0
        ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        ctx.load_verify_locations(cadata=other["cert"])
        key,cert=(self.home/(mine+ext) for ext in (".key",".pem"))
        require(local.owned(key,stat.S_ISREG) and local.owned(cert,stat.S_ISREG)
                and fingerprint(cert.read_text(encoding="ascii"))==info["offer"]["sha256"],
                "identity missing or changed")
        ctx.load_cert_chain(str(cert),str(key))
        return ctx

    def active(self, expected=None):
        with self.transaction() as db:
            return self.current(db,live=True,expected=expected)

    def verify_outcome(self, db, info, mid, evidence):
        """Apply the authenticated receiver's observation to the ORIGINAL revision."""
        row=db.execute("SELECT binding,state FROM records WHERE mid=? AND generation=? AND outgoing=1",
                       (mid,generation(info["plan"]))).fetchone()
        require(row and type(evidence) is dict and set(evidence)=={"id","binding","state"}
                and evidence["id"]==mid and evidence["binding"]==row["binding"]
                and evidence["state"]==("accepted" if info["role"]=="codex" else "queued"),
                "unrelated or unverified delivery evidence")
        if row["state"] not in ("pending","unknown"):
            require(row["state"]==evidence["state"],"conflicting receipt")
            return
        cur=db.execute("""UPDATE records SET state=? WHERE mid=? AND binding=?
                       AND outgoing=1 AND state IN ('pending','unknown')""",
                       (evidence["state"],mid,row["binding"]))
        require(cur.rowcount==1,"receipt changed while reconciling")

    def reserve(self, expected, mid, parent, outgoing, evidence=None):
        """Commit the last controllable hand-off, never hold this lock for host I/O."""
        require(isinstance(mid,str) and core.MID.fullmatch(mid), "invalid message ID")
        require(parent is None or (isinstance(parent,str) and core.MID.fullmatch(parent)),
                "invalid parent ID")
        with self.transaction() as db:
            info = self.current(db,live=True,expected=expected)
            gen = generation(info["plan"])
            if parent is not None and not outgoing:
                self.verify_outcome(db,info,parent,evidence)
            if parent is not None:
                hit = db.execute("""SELECT 1 FROM records WHERE mid=? AND generation=?
                    AND outgoing=? AND state IN ('accepted','queued')""",
                    (parent,gen,int(not outgoing))).fetchone()
                require(hit, "old, unresolved or unrelated parent")
            try:
                db.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?)",
                           (mid,gen,expected,int(outgoing),parent,"pending",int(time.time())))
            except sqlite3.IntegrityError:
                raise RelayError("duplicate ID; inspect the original receipt",mid=mid) from None

    def settle(self, expected, mid, state):
        require(state in ("accepted","queued","unknown","rejected"), "bad delivery state")
        with self.transaction() as db:
            cur = db.execute("""UPDATE records SET state=? WHERE mid=? AND binding=?
                                AND state IN ('unknown','pending')""",(state,mid,expected))
            require(cur.rowcount == 1, "record not pending")

    def receipt(self, mid, incoming_for=None):
        require(isinstance(mid,str) and core.MID.fullmatch(mid), "invalid message ID")
        with self.transaction() as db:
            rec = db.execute("SELECT * FROM records WHERE mid=?",(mid,)).fetchone()
            if incoming_for is not None:
                info=self.current(db,live=True,expected=incoming_for)
                if (not rec or rec["outgoing"] or
                        rec["generation"]!=generation(info["plan"])):
                    return dict(state="unknown")
                return dict(id=mid,binding=rec["binding"],state=rec["state"])
            require(rec, "no local record")
            replies=db.execute("""SELECT mid,state FROM records WHERE parent=?
                     AND generation=? AND outgoing!=? ORDER BY ts,mid""",
                     (mid,rec["generation"],rec["outgoing"])).fetchall()
            return dict(dict(rec),replies=[dict(a) for a in replies])

    def reconcile(self, expected, mid, evidence):
        with self.transaction() as db:
            info=self.current(db,live=True,expected=expected)
            if evidence.get("state") in ("accepted","queued"):
                self.verify_outcome(db,info,mid,evidence)
            else:
                require(evidence.get("state") in ("pending","unknown"),"invalid reply to receipt query")
                require(db.execute("SELECT 1 FROM records WHERE mid=? AND generation=? AND outgoing=1",
                                   (mid,generation(info["plan"]))).fetchone(), "unrelated receipt")
        return self.receipt(mid)


def read_json(path):
    require(path.is_file() and not local.redirected(path) and path.stat().st_size<=32768,
            "expected a small local JSON file")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def parser():
    ap = argparse.ArgumentParser(prog="hrelay peer",description="Opt-in two-seat channel")
    sub = ap.add_subparsers(dest="command",required=True)
    p = sub.add_parser("init")
    p.add_argument("--openssl",required=True,type=Path)
    p.add_argument("--ip",required=True)
    for op in ("offer","status","pause","revoke","serve","connect"):
        sub.add_parser(op)
    p = sub.add_parser("plan")
    p.add_argument("offer",type=Path)
    p.add_argument("--port",type=int,required=True)
    p.add_argument("--expires",type=int,required=True)
    p = sub.add_parser("enable")
    p.add_argument("plan",type=Path)
    p.add_argument("--confirm")
    for op in ("send","reply","receipt","check"):
        p = sub.add_parser(op)
        p.add_argument("id")
        if op=="reply":
            p.add_argument("parent")
        if op in ("send","reply"):
            p.add_argument("text",help="use - for stdin")
    return ap


def cli(args, caller):
    a=parser().parse_args(args)
    op=a.command
    import modes
    if op=="init":
        role,uid=caller()
        require((sys.platform=="darwin" and role=="codex") or (local.WINDOWS and role=="ag"),
                "expected an authorized Mac Codex or Windows Antigravity terminal")
        modes.advanced(core.STATE,role+":"+uid)
        core.private()
        return Pair(core.STATE/"peer",True).identity(role,role+":"+uid,Path.cwd(),a.ip,a.openssl)
    core.private(create=False)
    pair=Pair(core.STATE/"peer")
    if op in ("offer","plan","enable","serve","connect"):
        modes.advanced(core.STATE,pair.offer()["address"])
    if op in ("status","offer"):
        return getattr(pair,op)()
    if op in ("pause","revoke"):
        return pair.stop(op=="revoke")
    if op=="plan":
        return pair.propose(read_json(a.offer),a.port,a.expires)
    if op=="enable":
        return pair.enable(read_json(a.plan),a.confirm)
    import peer_wire
    if op in ("serve","connect"):
        return peer_wire.start(pair,op)
    offer=pair.offer()
    require(":".join(caller())==offer["address"] and str(Path.cwd().resolve())==offer["workspace"],
            "wrong seat or workspace")
    if op=="receipt":
        return pair.receipt(a.id)
    modes.advanced(core.STATE,offer["address"])
    info=pair.active()
    key=digest(info["plan"])
    req=dict(op=op,id=a.id,binding=key)
    if op=="check":
        return peer_wire.submit(pair,req)
    text=a.text if a.text!="-" else sys.stdin.read(core.MAX+1)
    core.check_text(text)
    req.update(text=text,parent=getattr(a,"parent",None))
    return peer_wire.submit(pair,req)
