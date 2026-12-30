"""Per-account storage, maintenance serialization and trusted host entry points."""
import contextlib
import os
from pathlib import Path
import shutil
import stat
import sys

WINDOWS = os.name == "nt"
SELECTED_HOSTS = frozenset()
if WINDOWS:
    import win_native
else:
    import fcntl


def dsh_available():
    return not WINDOWS or {"ag", "dsh"} <= SELECTED_HOSTS


def redirected(p):
    return p.is_symlink() or (WINDOWS and p.is_junction())


def owned(p, kind, private=True):
    st = p.lstat()
    if not kind(st.st_mode) or redirected(p):
        return False
    if WINDOWS:
        return win_native.private_owner(p)
    return st.st_uid == os.getuid() and (not private or not st.st_mode & 0o077)


def private_mkdir(p):
    if WINDOWS and sys.version_info < (3, 13):
        raise OSError("private directories require Python 3.13+ on Windows")
    # mkdir(parents=True) otherwise creates intermediate folders with default ACLs.
    for ancestor in reversed((p, *p.parents)):
        if not os.path.lexists(ancestor):
            ancestor.mkdir(mode=0o700, exist_ok=True)
            if not owned(ancestor, stat.S_ISDIR):
                raise OSError("could not establish a private directory")


@contextlib.contextmanager
def lock(root, shared=False):
    if WINDOWS:
        with win_native.lock(root, shared):
            yield
        return
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def locate_codex():
    if WINDOWS:
        return win_native.codex_exe()
    bundle = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex")
    if sys.platform == "darwin" and bundle.is_file() and os.access(bundle, os.X_OK):
        return str(bundle)
    return shutil.which("codex")


def locate_ag(managed=False):
    if WINDOWS:
        return win_native.agentapi(managed)
    expected = Path.home()/".gemini/antigravity/bin/agentapi"
    if not managed:
        return str(expected) if os.access(expected, os.X_OK) else None
    found = shutil.which("agentapi")
    try:
        if found and Path(found).samefile(expected):
            return found
    except OSError:
        pass
    return None


def ag_argv(executable, *args):
    if WINDOWS:
        # Never interpolate the message into cmd.exe or a batch command line.
        return [executable, "agentapi", *args]
    return [executable, *args]


def child_environment():
    allow = {"HOME", "PATH", "LANG", "TMPDIR", "CODEX_HOME", "USER", "LOGNAME", "LC_ALL", "SHELL"}
    if WINDOWS:
        allow.update({"LOCALAPPDATA", "APPDATA", "SYSTEMROOT", "USERPROFILE",
                      "PROGRAMFILES", "HOMEDRIVE", "HOMEPATH", "TEMP", "TMP", "USERNAME",
                      "WINDIR", "PATHEXT", "SYSTEMDRIVE", "COMSPEC"})
    return {k: v for k, v in os.environ.items() if k in allow}
