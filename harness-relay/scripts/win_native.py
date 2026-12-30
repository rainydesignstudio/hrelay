"""Windows-only per-user primitives. No service registration or shell dispatch."""
import contextlib
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import re
import time
import _winapi as win
from multiprocessing.connection import PipeConnection

K = c.WinDLL("kernel32", use_last_error=True)
A = c.WinDLL("advapi32", use_last_error=True)
P, D, H, B = c.c_void_p, w.DWORD, w.HANDLE, w.BOOL
ptr = c.POINTER
INVALID = P(-1).value


def func(lib, name, ret, *args):
    f = getattr(lib, name)
    f.argtypes, f.restype = args, ret
    return f


def checked(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


close = func(K, "CloseHandle", B, H)
free = func(K, "LocalFree", P, P)
current_process = func(K, "GetCurrentProcess", H)
open_process = func(K, "OpenProcess", H, D, B, D)
open_token = func(A, "OpenProcessToken", B, H, D, ptr(H))
get_token = func(A, "GetTokenInformation", B, H, D, P, D, ptr(D))
to_sid = func(A, "ConvertSidToStringSidW", B, P, ptr(P))
get_security = func(A, "GetNamedSecurityInfoW", D, w.LPCWSTR, D, D, ptr(P), P, ptr(P), P, ptr(P))
get_ace = func(A, "GetAce", B, P, D, ptr(P))
convert = func(A, "ConvertStringSecurityDescriptorToSecurityDescriptorW", B, w.LPCWSTR, D, ptr(P), P)
create_file = func(K, "CreateFileW", H, w.LPCWSTR, D, D, P, D, D, H)
create_pipe = func(K, "CreateNamedPipeW", H, w.LPCWSTR, D, D, D, D, D, D, P)


def sid_string(sid):
    raw = P()
    checked(to_sid(sid, c.byref(raw)))
    try:
        return c.wstring_at(raw)
    finally:
        free(raw)


def user_sid(process):
    token = H()
    checked(open_token(process, 8, c.byref(token)))  # TOKEN_QUERY
    try:
        length = D()
        get_token(token, 1, None, 0, c.byref(length))
        data = c.create_string_buffer(length.value)
        checked(get_token(token, 1, data, length, c.byref(length)))
        return sid_string(P.from_buffer(data).value)
    finally:
        close(token)


ME = user_sid(current_process())


def private_owner(path):
    if path.lstat().st_file_attributes & 0x400:  # reparse point
        return False
    owner, acl, sd = P(), P(), P()
    code = get_security(str(path), 1, 5, c.byref(owner), None, c.byref(acl), None, c.byref(sd))
    if code:
        raise c.WinError(code)
    try:
        if not owner.value or sid_string(owner) != ME or not acl.value:
            return False
        # ACL.AceCount, ACCESS_ALLOWED_ACE.SidStart. Reject unfamiliar allow forms.
        count = c.c_ushort.from_address(acl.value + 4).value
        # CPython's mkdir(0700) grants OW (Owner Rights), SY and BA.
        # OW only refers to this account after the owner check above.
        allowed = {ME, "S-1-5-18", "S-1-5-32-544", "S-1-3-4"}
        for i in range(count):
            ace = P()
            checked(get_ace(acl, i, c.byref(ace)))
            kind = c.c_ubyte.from_address(ace.value).value
            if kind == 1:  # deny
                continue
            if kind != 0 or sid_string(ace.value + 8) not in allowed:
                return False
        return True
    finally:
        free(sd)


@contextlib.contextmanager
def lock(root, shared):
    path = root / "maintenance.lock"
    if not private_owner(path):
        raise OSError("unsafe profile lock")
    # Mutual exclusion is enforced by CreateFile sharing modes, including across processes.
    handle = create_file(str(path), 0x80000000, int(shared), None, 3, 0x00200000, None)
    if handle == INVALID:
        if c.get_last_error() in (32, 33):
            raise BlockingIOError("profile busy")
        raise c.WinError(c.get_last_error())
    try:
        yield
    finally:
        close(handle)


def local_program(base, path):
    base, path = Path(base), Path(path)
    return (path.is_file() and path.resolve().is_relative_to(base.resolve()) and
            not any(x.is_symlink() or x.is_junction() for x in (path, *path.parents)))


def codex_exe():
    base = Path.home()/"AppData/Local/OpenAI/Codex/bin"
    choices = [f for f in base.glob("*/codex.exe") if local_program(base, f)]
    if len(choices) == 1:
        return str(choices[0])
    if len(choices) > 1:
        raise OSError("ambiguous desktop CLI versions")
    return None


def agentapi(managed):
    import shutil
    shim = Path.home()/".gemini/antigravity/bin/agentapi.bat"
    base = Path.home()/"AppData/Local/Programs/antigravity"
    exe = base/"resources/bin/language_server.exe"
    if not local_program(base, exe) or not local_program(shim.parent, shim):
        return None
    if managed:
        found = shutil.which("agentapi")
        if not found or not shim.samefile(found):
            return None
    # Match only the vendor launcher seen on this installation. Never run a .bat
    # with untrusted message text, even through subprocess with shell=False.
    lines = shim.read_text(encoding="utf-8-sig").strip().splitlines()
    if len(lines) != 2 or lines[0].strip().lower() != "@echo off":
        return None
    m = re.fullmatch(r'"([^"]+)"\s+agentapi\s+%\*', lines[1].strip())
    return str(exe) if m and Path(m[1]) == exe else None


class Security(c.Structure):
    _fields_ = [("length", D), ("descriptor", P), ("inherit", B)]


def pipe_name(directory, *, dsh_session=None):
    key = ME + "\n" + os.path.normcase(str(Path(directory).resolve()))
    if dsh_session is not None:
        key += "\ndsh\n" + dsh_session
    return "\\\\.\\pipe\\hrelay-" + hashlib.sha256(key.encode()).hexdigest()


def peer(handle, side):
    query = func(K, "GetNamedPipe" + side + "ProcessId", B, H, ptr(D))
    pid = D()
    checked(query(handle, c.byref(pid)))
    proc = open_process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    checked(proc)
    try:
        if user_sid(proc) != ME:
            raise PermissionError("wrong pipe principal")
    finally:
        close(proc)


def endpoint(name):
    sd = P()
    checked(convert("D:P(A;;GA;;;"+ME+")", 1, c.byref(sd), None))
    try:
        sa = Security(c.sizeof(Security), sd.value, False)
        # First instance only, duplex, overlapped, message mode, reject remote clients.
        h = create_pipe(name, 0x00080003 | 0x40000000, 4 | 2 | 8, 1,
                        65536, 131072, 1000, c.byref(sa))
        checked(h != INVALID)
        return h
    finally:
        free(sd)


def unpack(conn, limit, wait):
    if not conn.poll(wait):
        raise TimeoutError("local receiver timeout")
    data = conn.recv_bytes(limit)
    obj = json.loads(data.decode())
    if not isinstance(obj, dict):
        raise ValueError("expected object")
    return obj


@contextlib.contextmanager
def incoming(conn, deadline=None, done=None):
    """Accept one local peer. Cancel the outstanding OS request before closing."""
    handle = conn.fileno()
    disconnect = func(K, "DisconnectNamedPipe", B, H)
    ov = win.ConnectNamedPipe(handle, overlapped=True)
    connected = False
    try:
        while True:
            if done is not None and done.is_set():
                raise InterruptedError("receiver stopped")
            ms = 500
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("receiver expired")
                ms = max(1, min(ms, int(left * 1000)))
            if win.WaitForSingleObject(ov.event, ms) != win.WAIT_TIMEOUT:
                break
        _, err = ov.GetOverlappedResult(True)
        connected = True
        if err:
            raise c.WinError(err)
        peer(handle, "Client")
        yield conn
    finally:
        if not connected:
            ov.cancel()
            ov.GetOverlappedResult(True)
        disconnect(handle)


def serve(directory, handler, *, ready=None, done=None):
    with PipeConnection(endpoint(pipe_name(directory))) as conn:
        if ready is not None:
            ready.set()
        while done is None or not done.is_set():
            try:
                with incoming(conn, done=done):
                    request = unpack(conn, 120000, 4)
                    try:
                        reply = handler(request)
                    except Exception:
                        reply = {"error": "request refused or result uncertain"}
                    conn.send_bytes(json.dumps(reply).encode())
                    # Do not drop the buffered response before the client receives it.
                    if conn.poll(2):
                        conn.recv_bytes(1)
            except (OSError, EOFError, ValueError):
                pass


@contextlib.contextmanager
def outgoing(name, timeout):
    until = time.monotonic() + min(2, timeout)
    while True:
        try:
            handle = win.CreateFile(name, win.GENERIC_READ | win.GENERIC_WRITE, 0, win.NULL,
                                    win.OPEN_EXISTING, win.FILE_FLAG_OVERLAPPED | 0x00110000, win.NULL)
            break
        except OSError as exc:
            if exc.winerror != win.ERROR_PIPE_BUSY or time.monotonic() >= until:
                raise
            time.sleep(.025)
    with PipeConnection(handle) as conn:
        peer(handle, "Server")
        win.SetNamedPipeHandleState(handle, win.PIPE_READMODE_MESSAGE, None, None)
        yield conn


def request(directory, data, timeout=30):
    with outgoing(pipe_name(directory), timeout) as conn:
        conn.send_bytes(json.dumps(data).encode())
        result = unpack(conn, 16384, timeout)
        try:
            conn.send_bytes(b".")
        except OSError:
            pass
        return result
