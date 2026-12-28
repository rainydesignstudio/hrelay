"""Run only as an Antigravity-managed Sidecar."""
import os, sys, socket, signal, stat, fcntl, shutil, sqlite3, uuid
from contextlib import closing
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from relay_core import STATE, SOCK, require, private, envelope, receive, wire, run_cli, RelayError
import handoff
import links

# Only the application-provided agentapi on the managed sidecar PATH.
def executable():
    found=shutil.which('agentapi')
    try:
        if found and Path(found).samefile(Path.home()/'.gemini/antigravity/bin/agentapi'):
            return found
    except OSError:
        pass
    return None


AG = executable()
INSTANCE = uuid.uuid4().hex


def handle(req):
    if req.get('op')=='status':
        return dict(online=True,agentapi=bool(AG),senders=['codex','dsh'],
                    handoff=1,link=links.PROTOCOL,instance=INSTANCE)
    require(req.get('op')=='link-send' and type(req.get('link')) is int and req['link']==links.PROTOCOL
            and req.get('instance')==INSTANCE and AG,'incompatible or reloaded receiver')
    uid=req.get('uid')
    origin=req.get('origin')
    require(origin in ('codex','dsh'), 'unsupported sender')
    meta=req.get('handoff')
    if meta is not None:
        handoff.validate(meta,handoff.REPLY if req.get('parent') else handoff.SEND)
        require('task' in meta and 'round' in meta,'missing handoff binding')
    text=envelope((origin,req.get('src')),('ag',uid),req['mid'],req['text'],req.get('parent'),meta)
    with closing(links.existing(STATE)) as db:
        require(handoff.fetch(db,req['mid'])==meta,'wrong handoff')
        links.claim(db,req['mid'],origin+':'+req['src'],'ag:'+uid,req.get('parent'))
    run_cli([AG,'send-message',uid,text])
    return dict(state='accepted',id=uid)

def main():
    private()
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
