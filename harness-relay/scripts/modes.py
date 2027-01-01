"""Per-installation choices. A mode never authorizes an operation."""
from contextlib import contextmanager
import json
import os
import stat
import tempfile
import time

import local_platform as local
from relay_core import RelayError, require, valid_for

CHOICES = ("lite", "standard", "advanced")
CONFIG = "config.json"
MAX_BYTES = 4 * 1024 * 1024


def address(value):
    require(isinstance(value, str), "expected full address")
    host, _, uid = value.partition(":")
    require(valid_for(host, uid), "expected full HOST:ID")
    return value


def unique(pairs):
    value = dict(pairs)
    require(len(value) == len(pairs), "duplicate configuration key")
    return value


def safe(root):
    require(root.is_absolute() and local.owned(root, stat.S_ISDIR), "unsafe profile directory")


@contextmanager
def locked(root, *, create=False):
    """Serialize local control updates and final claims, never host I/O."""
    if create:
        local.private_mkdir(root)
    safe(root)
    if local.WINDOWS and not os.path.lexists(root / "maintenance.lock"):
        try:
            (root / "maintenance.lock").touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
    until = time.monotonic() + 4
    while True:
        lock = local.lock(root)
        try:
            lock.__enter__()
            break
        except BlockingIOError:
            if time.monotonic() >= until:
                raise RelayError("profile busy", code="STORE_BUSY")
            time.sleep(.01)
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def read(path):
    safe(path.parent)
    require(local.owned(path, stat.S_ISREG) and path.stat().st_nlink == 1
            and path.stat().st_size <= MAX_BYTES, "unsafe configuration file")
    obj = json.loads(path.read_bytes(), object_pairs_hook=unique)
    require(type(obj) is dict and type(obj.get("schema")) is int and obj["schema"] == 1,
            "unsupported profile schema")
    return obj


def replace(path, value):
    """Caller holds the profile lock. Never overwrite a malformed or redirected file."""
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    require(len(raw) <= MAX_BYTES, "configuration too large")
    safe(path.parent)
    if os.path.lexists(path):
        read(path)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        if not local.WINDOWS:
            fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if os.path.lexists(name):
            os.unlink(name)


def load(root):
    try:
        data = read(root / CONFIG)
        require(set(data) == {"schema", "default", "sessions"} and data["default"] in CHOICES
                and type(data["sessions"]) is dict, "invalid mode configuration")
        for key, mode in data["sessions"].items():
            address(key)
            require(mode in CHOICES, "invalid session mode")
        return data
    except (OSError, ValueError, RelayError, RecursionError) as exc:
        raise RelayError("missing or invalid config.json; check this installation",
                         code="MODE_INVALID") from exc


def effective(root, actor):
    data = load(root)
    return data["sessions"].get(address(actor), data["default"])


def advanced(root, actor):
    require(effective(root, actor) == "advanced", "requires Advanced mode and separate authorization")


def selection(data, actor):
    sessions = data["sessions"]
    return dict(default=data["default"], session=actor,
                source="session" if actor in sessions else "default",
                mode=sessions.get(actor, data["default"]))


def command(args, root, current):
    op = args.action
    require(bool(args.choice) == (op in ("set", "default")), "specify a mode only for set or default")
    if op == "list":
        return dict(modes=list(CHOICES), lite="local Codex + AG, one reply within 48h at most, no ledger",
                    standard="30-day metadata, handoff and receipts",
                    advanced="standard plus optional integrations")
    actor = None if op == "default" else address(":".join(current()))
    if op == "show":
        return selection(load(root), actor)
    with locked(root, create=op == "default"):
        path = root / CONFIG
        if op == "default" and not os.path.lexists(path):
            require(not any(os.path.lexists(root / f) for f in ("relations.json", "routes.sqlite3"))
                    and not os.path.lexists(root.parent / "current"),
                    "incomplete profile; use the verified recovery point")
            import relations
            relations.save(root, relations.empty())
            data = dict(schema=1, default=args.choice, sessions={})
        else:
            data = load(root)
        if op == "set":
            data["sessions"][actor] = args.choice
        elif op == "clear":
            data["sessions"].pop(actor, None)
        else:
            data["default"] = args.choice
        replace(path, data)
        return selection(data, actor)
