"""A DSH shell waits for one message from one named peer. No transcript access."""
import contextlib
import os
if os.name != "nt":
    import fcntl
import socket
import stat
import time
import handoff
import links
import sqlite3
import local_platform as local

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
    if local.WINDOWS:
        require(valid_for('dsh', uid), 'invalid DSH session')
        w = local.win_native
        name = w.pipe_name(STATE, dsh_session=uid)
        try:
            handle = w.endpoint(name)
        except PermissionError as exc:
            raise RelayError('this DSH session is already waiting or access denied') from exc
        with w.PipeConnection(handle) as pipe:
            yield pipe
        return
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
    unavailable = 'DSH is not waiting; have the intended DSH session run hrelay receive --from ' + ':'.join(src)
    expected = {'target': ':'.join(dst), 'from': ':'.join(src),'link':links.PROTOCOL}
    if local.WINDOWS:
        require(src[0]=='ag' and valid_for('dsh',dst[1]) and local.dsh_available(),
                'Windows DSH requires AG in this profile')
        w = local.win_native
        with contextlib.ExitStack() as stack:
            try:
                pipe = stack.enter_context(w.outgoing(w.pipe_name(STATE, dsh_session=dst[1]), 0))
                ready = w.unpack(pipe, 1024, 5)
            except (EOFError, OSError, ValueError) as exc:
                raise RelayError(unavailable, code='RECEIVER_UNAVAILABLE') from exc
            require(ready == expected, 'incompatible receiver or receiver expects another peer')
            yield pipe
        return
    path = _path(dst[1])
    if not _socket_ok(path):
        raise RelayError(unavailable, code='RECEIVER_UNAVAILABLE')
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(5)
        try:
            conn.connect(str(path))
            ready = receive(conn, 1024)
        except (OSError, ValueError):
            raise RelayError(unavailable, code='RECEIVER_UNAVAILABLE')
        require(ready == expected,
                'incompatible receiver or receiver expects another peer')
        yield conn

def deliver(conn, mid, body, parent, meta=None):
    payload = wire({'id':mid, 'text':body, 'reply_to':parent})
    expected={'received':mid}
    if meta is not None:expected['handoff']=1
    if local.WINDOWS:
        try:
            conn.send_bytes(payload)
            require(local.win_native.unpack(conn, 1024, 5) == expected, 'unconfirmed DSH delivery')
        except EOFError as exc:
            raise RelayError('unconfirmed DSH delivery') from exc
        try:
            conn.send_bytes(b'.')
        except (EOFError, OSError):
            pass
        return
    conn.sendall(payload)
    require(receive(conn, 1024) == expected, 'unconfirmed DSH delivery')

@contextlib.contextmanager
def _incoming(server, deadline):
    if local.WINDOWS:
        with local.win_native.incoming(server, deadline) as pipe:
            yield pipe
    else:
        server.settimeout(max(0.01, deadline-time.monotonic()))
        conn, _ = server.accept()
        with conn:
            conn.settimeout(max(0.01, min(5.0, deadline-time.monotonic())))
            yield conn

def wait_one(db, dst, src, timeout):
    require(dst[0] == 'dsh', 'receive must run in the target DSH session')
    require(not local.WINDOWS or (src[0]=='ag' and local.dsh_available()),
            'Windows DSH requires AG in this profile')
    require(1 <= timeout <= 600, 'timeout must be 1..600 seconds')
    deadline = time.monotonic() + timeout
    target, sender = ':'.join(dst), ':'.join(src)
    before=links.ticket(db,sender,target)
    with _bound(dst[1]) as server:
        while time.monotonic() < deadline:
            with contextlib.ExitStack() as stack:
                try:
                    conn = stack.enter_context(_incoming(server, deadline))
                    require(links.ticket(db,sender,target)==before, 'Link changed during wait')
                    ready = wire({'target':target,'from':sender,'link':links.PROTOCOL})
                    if local.WINDOWS:
                        conn.send_bytes(ready)
                        data = local.win_native.unpack(conn, 120000, max(0, min(5, deadline-time.monotonic())))
                    else:
                        conn.sendall(ready)
                        data = receive(conn, 120000)
                    mid = data.get('id')
                    parent = data.get('reply_to')
                    require(isinstance(mid,str) and MID.fullmatch(mid),'bad id')
                    require(parent is None or (isinstance(parent,str) and MID.fullmatch(parent)), 'bad parent')
                    row = db.execute('SELECT src,dst,parent,state FROM messages WHERE mid=?',(mid,)).fetchone()
                    require(row == (sender,target,parent,'pending'), 'unexpected sender or message')
                    meta=handoff.fetch(db,mid)
                    msg = envelope(src,dst,mid,data.get('text'),parent,meta)
                    links.claim(db,mid,sender,target,parent,expected=before,deadline=deadline)
                except (EOFError, RelayError, OSError, ValueError, sqlite3.Error):
                    continue
                # Only acknowledge the CLI receipt. Model confirmation needs a real reply.
                print(msg, flush=True)
                ack={'received':mid}
                if meta is not None:ack['handoff']=1
                if local.WINDOWS:
                    # Printing consumed this slot. A lost ACK cannot authorize another delivery.
                    try:
                        conn.send_bytes(wire(ack))
                        if conn.poll(2):
                            conn.recv_bytes(1)
                    except (EOFError, OSError, ValueError):
                        pass
                else:
                    conn.sendall(wire(ack))
                return
    raise RelayError('DSH receive timed out; listener closed')
