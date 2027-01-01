"""An opt-in, single-pair TLS connection. Local commands never become remote commands."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import queue
import select
import socket
import stat
import struct
import sys
import ssl
import threading
import time

import local_platform as local
import relay_core as core
from relay_core import RelayError, require
from pairing import digest, generation, show

LIMIT = 120000


def frame(sock, value):
    buf = core.wire(value)
    require(len(buf)<=LIMIT, "frame too large")
    sock.sendall(struct.pack("!I",len(buf))+buf)


def read_exact(sock, count):
    data = bytearray()
    while len(data)<count:
        part=sock.recv(count-len(data))
        if not part:
            raise EOFError("connection closed")
        data.extend(part)
    return bytes(data)


def read_frame(sock):
    size=struct.unpack("!I",read_exact(sock,4))[0]
    require(0<size<=LIMIT, "invalid frame length")
    obj=json.loads(read_exact(sock,size).decode("utf-8"))
    require(type(obj) is dict, "invalid frame")
    return obj


def socket_path(pair):
    return pair.home/"wire.sock"


def submit(pair, req):
    """Only the already-authorized local caller can request a send."""
    try:
        if local.WINDOWS:
            result=local.win_native.request(pair.home,req,timeout=45)
        else:
            path=socket_path(pair)
            require(local.owned(path,stat.S_ISSOCK), "unsafe local endpoint")
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(45)
                conn.connect(str(path))
                conn.sendall(core.wire(req))
                result=core.receive(conn,LIMIT)
    except (OSError,EOFError,ValueError) as exc:
        raise RelayError("check original ID before any further action",mid=req["id"]) from exc
    if result.get("error") or (req["op"]!="check" and result.get("state")=="unknown"):
        raise RelayError("peer request refused or uncertain; check original ID",mid=req["id"])
    return result


class Session:
    def __init__(self,pair,deliver,*,guard=None):
        self.guard=guard
        self.pair=pair
        self.info=pair.active()
        self.plan=self.info["plan"]
        self.key=digest(self.plan)
        self.role=self.info["role"]
        self.other="ag" if self.role=="codex" else "codex"
        self.deliver=deliver
        self.jobs=queue.Queue(maxsize=1)
        self.ready=threading.Event()
        self.done=threading.Event()
        self.pending=None

    def authenticate(self, sock):
        cert=sock.getpeercert(binary_form=True)
        require(sock.version()=="TLSv1.3" and
                hashlib.sha256(cert).hexdigest()==self.plan[self.other]["sha256"],
                "wrong certificate")
        self.pair.active(self.key)
        frame(sock,dict(hello=self.key,role=self.role))
        require(read_frame(sock)==dict(hello=self.key,role=self.other), "different peer approval")
        self.pair.active(self.key)

    def local_call(self,req):
        require(self.ready.is_set() and req.get("binding")==self.key, "not connected to this pair")
        self.pair.active(self.key)
        require(req.get("op") in ("send","reply","check"), "invalid action")
        require(isinstance(req.get("id"),str) and core.MID.fullmatch(req["id"]), "invalid ID")
        if req["op"]=="check":
            row=self.pair.receipt(req["id"])
            require(row["outgoing"] and row["generation"]==generation(self.plan),
                    "cannot check unrelated receipt")
        else:
            core.check_text(req.get("text"))
            require((req["op"]=="reply")==(req.get("parent") is not None), "invalid reply")
        answer=queue.Queue(maxsize=1)
        try:
            self.jobs.put_nowait((req,answer,time.monotonic()+3))
        except queue.Full:
            return {"error":"busy"}
        try:
            return answer.get(timeout=40)
        except queue.Empty:
            return {"error":"unknown"}

    def local_server(self):
        if local.WINDOWS:
            local.win_native.serve(self.pair.home,self.local_call,ready=self.ready,done=self.done)
            return
        path=socket_path(self.pair)
        with socket.socket(socket.AF_UNIX) as listener:
            if os.path.lexists(path):
                require(local.owned(path,stat.S_ISSOCK), "unsafe peer socket")
                with socket.socket(socket.AF_UNIX) as check:
                    check.settimeout(1)
                    try:
                        check.connect(str(path))
                    except ConnectionRefusedError:
                        path.unlink()
                    else:
                        raise RelayError("peer endpoint is busy")
            listener.bind(str(path))
            stamp=path.stat().st_ino
            try:
                os.chmod(path,0o600)
                listener.listen(3)
                listener.settimeout(.25)
                self.ready.set()
                while not self.done.is_set():
                    try:
                        conn,_=listener.accept()
                    except TimeoutError:
                        continue
                    with conn:
                        conn.settimeout(3)
                        try:
                            result=self.local_call(core.receive(conn,LIMIT))
                        except Exception:
                            result={"error":"refused or unknown"}
                        with contextlib.suppress(OSError):
                            conn.sendall(core.wire(result))
            finally:
                if path.exists() and path.stat().st_ino==stamp:
                    path.unlink()

    def send_job(self,sock):
        if self.pending:
            if time.monotonic()>self.pending[2]:
                raise TimeoutError("acknowledgement timed out")
            return
        try:
            req,answer,deadline=self.jobs.get_nowait()
        except queue.Empty:
            return
        try:
            require(time.monotonic()<deadline, "stale local command")
            self.pair.active(self.key)
            packet=dict(id=req["id"],op=req["op"])
            if req["op"]!="check":
                packet.update(parent=req.get("parent"),text=req["text"])
                if packet["parent"]:
                    packet["proof"]=self.pair.receipt(packet["parent"],incoming_for=self.key)
                if self.guard:self.guard()
                self.pair.reserve(self.key,req["id"],packet["parent"],True)
        except Exception:
            answer.put_nowait({"error":"refused"})
            return
        self.pending=(req,answer,time.monotonic()+35)
        frame(sock,packet)

    def receive(self,msg):
        """No peer-provided program, workspace, arguments or recipient is executed."""
        fields={"op","id","text","parent"}
        if msg.get("op")=="reply":
            fields.add("proof")
        require(set(msg)==fields and msg["op"] in ("send","reply"),
                "unsupported message")
        require((msg["parent"] is not None)==(msg["op"]=="reply"),"invalid parent")
        src=self.plan[self.other]["address"].split(":")
        dst=self.plan[self.role]["address"].split(":")
        mid=msg["id"]
        packet=core.envelope(src,dst,mid,msg["text"],msg["parent"])
        if self.guard:self.guard()
        self.pair.reserve(self.key,mid,msg["parent"],False,msg.get("proof"))
        state="unknown"
        try:
            self.deliver(dst[1],packet)
            state="accepted" if self.role=="ag" else "queued"
        except (OSError,RelayError,ValueError):
            pass
        finally:
            self.pair.settle(self.key,mid,state)
        return dict(op="ack",id=mid,state=state)

    def response(self,msg):
        require(self.pending, "unexpected receipt")
        req,answer,_=self.pending
        fields={"op","state","id"}
        if req["op"]=="check":
            fields.add("proof")
        require(set(msg)==fields, "unexpected receipt format")
        expected="queued" if self.other=="codex" else "accepted"
        require(msg["id"]==req["id"] and msg["state"] in (expected,"unknown","pending"),
                "invalid receipt")
        if req["op"]=="check":
            require(type(msg["proof"]) is dict and msg["proof"].get("state")==msg["state"],
                    "inconsistent receipt query")
            result=self.pair.reconcile(self.key,req["id"],msg["proof"])
        else:
            require(msg["state"]!="pending", "incomplete ack")
            self.pair.settle(self.key,msg["id"],msg["state"])
            result=dict(id=msg["id"],reply_to=req.get("parent"),state=msg["state"],
                        sender=self.plan[self.role]["address"],recipient=self.plan[self.other]["address"])
        self.pending=None
        answer.put_nowait(result)

    def run(self,sock,local_server=True):
        sock.settimeout(5)
        self.authenticate(sock)
        worker=None
        if local_server:
            def endpoint():
                try:
                    self.local_server()
                finally:
                    self.done.set()
                    self.ready.clear()
            worker=threading.Thread(target=endpoint,daemon=True)
            worker.start()
        else:
            self.ready.set()
        stopping=None
        next_check=0
        try:
            while not self.done.is_set():
                # A local change stops an idle session without sending a heartbeat.
                # Each real handoff rechecks the current grant in the reservation.
                if time.monotonic()>=next_check:
                    info=self.pair.status()
                    if info["expired"] or info["plan"]!=show(self.plan):
                        break
                    next_check=time.monotonic()+.25
                if info["state"]!="enabled":
                    if not stopping:
                        stopping=(info["state"],time.monotonic()+2)
                        frame(sock,dict(op="stop",state=stopping[0]))
                    if time.monotonic()>stopping[1]:
                        break
                elif stopping:
                    break
                else:
                    self.send_job(sock)
                if not sock.pending() and not select.select([sock],[],[],.08)[0]:
                    continue
                cmd=read_frame(sock)
                op=cmd.get("op")
                if op=="stop" and set(cmd)=={"op","state"} and cmd["state"] in ("revoked","paused"):
                    outcome=self.pair.stop(cmd["state"]=="revoked",self.key,peer=True)
                    frame(sock,dict(op="stopped",state=outcome["state"]))
                    break
                if stopping:
                    if cmd=={"op":"stopped","state":stopping[0]}:
                        self.pair.acknowledge(self.key,stopping[0])
                        break
                    continue
                if op=="ack":
                    self.response(cmd)
                elif op=="check" and set(cmd)=={"op","id"}:
                    seen=self.pair.receipt(cmd["id"],incoming_for=self.key)
                    frame(sock,dict(op="ack",id=cmd["id"],state=seen["state"],proof=seen))
                else:
                    frame(sock,self.receive(cmd))
        finally:
            self.ready.clear()
            self.done.set()
            if self.pending:
                req,answer,_=self.pending
                if req["op"]!="check":
                    with contextlib.suppress(Exception):
                        self.pair.settle(self.key,req["id"],"unknown")
                answer.put_nowait({"error":"interrupted"})
            if worker:
                worker.join(timeout=1)


def host_delivery(role):
    if role=="codex":
        exe=local.locate_codex()
        require(exe, "Codex CLI unavailable")
        return lambda uid, packet: core.run_cli([exe,"queue","--thread",uid,"--message",packet],
                                                env=local.child_environment())
    require(os.environ.get("ANTIGRAVITY_LS_ADDRESS"),"use an app-managed AG sidecar")
    exe=local.locate_ag(managed=True)
    require(exe,"managed agentapi unavailable")
    return lambda uid,packet: core.run_cli(local.ag_argv(exe,"send-message",uid,packet))


def start(pair,op):
    info=pair.active()
    role=info["role"]
    require((role=="codex" and op=="serve") or (role=="ag" and op=="connect"),"wrong peer role")
    require((role=="codex" and sys.platform=="darwin") or (role=="ag" and local.WINDOWS),
            "unsupported peer platform")
    import modes
    def guard():
        modes.advanced(core.STATE,info["offer"]["address"])
    guard()
    session=Session(pair,host_delivery(role),guard=guard)
    context=pair.context(info)
    mac,win=info["plan"]["codex"],info["plan"]["ag"]
    dest=mac["ip"],info["plan"]["port"]
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
        s.settimeout(10)
        if role=="codex":
            s.bind(dest)
            s.listen(1)
            s.settimeout(1)
            while True:
                pair.active(session.key)
                try:
                    raw,addr=s.accept()
                except TimeoutError:
                    continue
                with raw:
                    if addr[0]!=win["ip"]:
                        continue
                    raw.settimeout(5)
                    try:
                        tls=context.wrap_socket(raw,server_side=True)
                    except (ssl.SSLError, TimeoutError):
                        continue
                    with tls:
                        session.run(tls)
                    break
        else:
            s.bind((win["ip"],0))
            s.connect(dest)
            with context.wrap_socket(s,server_hostname=mac["instance"]+".invalid") as tls:
                session.run(tls)
    return pair.status()
