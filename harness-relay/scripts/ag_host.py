"""Run only as an Antigravity-managed Sidecar."""
import os, sys, socket, signal, stat, sqlite3, uuid
from contextlib import closing
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from relay_core import STATE, SOCK, require, private, envelope, receive, wire, run_cli, RelayError
from relay_core import VERSION
import handoff
import links
import lite

import local_platform as local

AG = local.locate_ag(managed=True)
INSTANCE = uuid.uuid4().hex
WINDOW = lite.Window(INSTANCE)


def lite_ready():
    # An unavailable or ambiguous Codex executable must not break other AG routes.
    try:
        return bool(AG and (not local.SELECTED_HOSTS or
                    {'ag','codex'} <= local.SELECTED_HOSTS) and local.locate_codex())
    except OSError:
        return False


def deliver_lite(target, packet):
    host, uid = target.split(":")
    if host == "ag":
        run_cli(local.ag_argv(AG, "send-message", uid, packet))
    else:
        exe = local.locate_codex()
        require(host == "codex" and exe, "Codex unavailable")
        run_cli([exe,"queue","--thread",uid,"--message",packet],env=local.child_environment())


def handle(req):
    senders = ['codex','dsh'] if local.dsh_available() else ['codex']
    if req.get('op')=='status':
        return dict(online=True,version=VERSION,agentapi=bool(AG),senders=senders,
                    handoff=1,link=links.PROTOCOL,instance=INSTANCE,
                    lite=int(lite_ready()))
    require(req.get('version')==VERSION and type(req.get('link')) is int and req['link']==links.PROTOCOL
            and req.get('instance')==INSTANCE and AG,'incompatible or reloaded receiver')
    if req.get("op") in ("lite-prepare","lite-send","lite-reply"):
        try:
            if not lite_ready():lite.failure("no compatible receiver")
            return WINDOW.handle(STATE,req,deliver_lite)
        except RelayError as exc:
            return {"error":"Lite request refused or outcome unknown","lite_code":exc.code}
    require(req.get("op")=="link-send","unknown operation")
    uid=req.get('uid')
    origin=req.get('origin')
    require(origin in senders, 'unsupported sender')
    meta=req.get('handoff')
    if meta is not None:
        handoff.validate(meta,handoff.REPLY if req.get('parent') else handoff.SEND)
        require('task' in meta and 'round' in meta,'missing handoff binding')
    text=envelope((origin,req.get('src')),('ag',uid),req['mid'],req['text'],req.get('parent'),meta)
    with closing(links.existing(STATE)) as db:
        require(handoff.fetch(db,req['mid'])==meta,'wrong handoff')
        links.claim(db,req['mid'],origin+':'+req['src'],'ag:'+uid,req.get('parent'))
    run_cli(local.ag_argv(AG,'send-message',uid,text))
    return dict(state='accepted',id=uid)

def main():
    private()
    if local.WINDOWS:
        return local.win_native.serve(STATE, handle)
    import fcntl
    lock=open(STATE/'ag.lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if os.path.lexists(SOCK):
        st=SOCK.lstat()
        require(stat.S_ISSOCK(st.st_mode) and st.st_uid==os.getuid(),'refusing unsafe socket path')
        SOCK.unlink()
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(SOCK));os.chmod(SOCK,0o600);listener.listen(12)
        signal.signal(signal.SIGTERM, lambda *x: sys.exit(0))
        try:
            while True:
                conn,_=listener.accept()
                with conn:
                    conn.settimeout(4)
                    try:
                        reply=handle(receive(conn,120000))
                    except (RelayError,sqlite3.Error,OSError):reply={'error':'Link unavailable or delivery uncertain'}
                    except Exception as e:reply={'error':'sidecar failure: '+type(e).__name__}
                    try:conn.sendall(wire(reply))
                    except OSError:pass
        finally:
            SOCK.unlink(missing_ok=True)

if __name__=='__main__':main()
