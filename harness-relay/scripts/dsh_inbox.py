"""A DSH shell waits for one message from one named peer. No transcript access."""
import contextlib
import fcntl
import os
import socket
import stat
import time
import handoff
import links
import sqlite3

from relay_core import STATE, MID, RelayError, envelope, private, receive, require, valid_for, wire

def _path(uid):
    require(valid_for('dsh', uid), 'invalid DSH session')
    p = STATE / ('ds-' + uid[8:] + '.sock')
    require(len(os.fsencode(p)) < 104, 'relay socket path too long')
    return p

def _socket_ok(p):
    try:
        st = p.lstat()
    except FileNotFoundError:
        return False
    require(stat.S_ISSOCK(st.st_mode) and st.st_uid == os.getuid()
            and not st.st_mode & 0o077, 'unsafe DSH receiver')
    return True

@contextlib.contextmanager
def _bound(uid):
    private()
    path = _path(uid)
    # Hold the lock until unlink, so a second caller cannot evict a live listener.
    fd = os.open(path.with_suffix('.lock'), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+b') as lock, socket.socket(socket.AF_UNIX) as server:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid()
                and not st.st_mode & 0o077, 'unsafe receiver lock')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RelayError('this DSH session is already waiting')
        if _socket_ok(path):
            path.unlink()
        server.bind(str(path))
        try:
            os.chmod(path, 0o600)
            server.listen(2)
            yield server
        finally:
            path.unlink(missing_ok=True)

@contextlib.contextmanager
def connect_peer(src, dst):
    """Check the recipient and its allowed sender before reserving an ID or sending text."""
    private()
    path = _path(dst[1])
    unavailable = 'DSH is not waiting; have the intended DSH session run hrelay receive --from ' + ':'.join(src)
    if not _socket_ok(path):
        raise RelayError(unavailable, code='RECEIVER_UNAVAILABLE')
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(5)
        try:
            conn.connect(str(path))
            ready = receive(conn, 1024)
        except (OSError, ValueError):
            raise RelayError(unavailable, code='RECEIVER_UNAVAILABLE')
        require(ready == {'target': ':'.join(dst), 'from': ':'.join(src),'link':links.PROTOCOL},
                'incompatible receiver or receiver expects another peer')
        yield conn

def deliver(conn, mid, body, parent, meta=None):
    conn.sendall(wire({'id':mid, 'text':body, 'reply_to':parent}))
    expected={'received':mid}
    if meta is not None:expected['handoff']=1
    require(receive(conn, 1024) == expected, 'unconfirmed DSH delivery')

def wait_one(db, dst, src, timeout):
    require(dst[0] == 'dsh', 'receive must run in the target DSH session')
    require(1 <= timeout <= 600, 'timeout must be 1..600 seconds')
    deadline = time.monotonic() + timeout
    target, sender = ':'.join(dst), ':'.join(src)
    before=links.ticket(db,sender,target)
    with _bound(dst[1]) as server:
        while time.monotonic() < deadline:
            server.settimeout(max(0.01, deadline-time.monotonic()))
            try:
                conn, _ = server.accept()
            except TimeoutError:
                break
            with conn:
                try:
                    conn.settimeout(max(0.01, min(5.0, deadline-time.monotonic())))
                    require(links.ticket(db,sender,target)==before, 'Link changed during wait')
                    conn.sendall(wire({'target':target,'from':sender,'link':links.PROTOCOL}))
                    data = receive(conn, 120000)
                    mid = data.get('id')
                    parent = data.get('reply_to')
                    require(isinstance(mid,str) and MID.fullmatch(mid),'bad id')
                    require(parent is None or (isinstance(parent,str) and MID.fullmatch(parent)), 'bad parent')
                    row = db.execute('SELECT src,dst,parent,state FROM messages WHERE mid=?',(mid,)).fetchone()
                    require(row == (sender,target,parent,'pending'), 'unexpected sender or message')
                    meta=handoff.fetch(db,mid)
                    msg = envelope(src,dst,mid,data.get('text'),parent,meta)
                    links.claim(db,mid,sender,target,parent)
                except (RelayError, OSError, ValueError, sqlite3.Error):
                    continue
                # Only acknowledge the CLI receipt. Model confirmation needs a real reply.
                print(msg, flush=True)
                ack={'received':mid}
                if meta is not None:ack['handoff']=1
                conn.sendall(wire(ack))
                return
    raise RelayError('DSH receive timed out; listener closed')
