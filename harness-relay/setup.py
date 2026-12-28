#!/usr/bin/env python3
"""Offline hrelay package check and per-user installation. No network or daemon."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import socket
import sqlite3
import stat
import sys
import tarfile
import time

VERSION = "0.2.3.0"
LICENSE_SHA = "4123a8a01606e7284ab7e4edd83e2721c4a24cc5947323e40f4b5d1f50a2b3e7"
LEGACY = "0.1.4.0"
OLD_SUM = "fcca468130c09267872c35ba287816ebfaaf4675729be39b08e569e4ae18ed5b"
HERE = Path(__file__).resolve().parent
SUM = "SHA256SUMS.txt"
HOSTS = ("codex", "ag", "dsh")
BASE = set("""README.md SKILL.md agents/openai.yaml
adapters/dsh-desktop/index.mjs adapters/dsh-desktop/sessions.mjs
scripts/ag_host.py scripts/ag_probe.py scripts/ag_sessions.py scripts/codex_host.py
scripts/dsh_inbox.py scripts/dsh_wake.py scripts/handoff.py scripts/host_bridge.py
scripts/hrelay.py scripts/hrelay_mcp.py scripts/mcp_context.py scripts/provision.py scripts/relay_core.py
tests/dsh_wake_test.mjs tests/session_test.mjs tests/handoff_test.py tests/host_test.py
tests/mcp_test.py tests/relay_test.py""".split())
EXTRA = {"setup.py", "README.en.md", "scripts/installed.py", "tests/setup_test.py"}
FILES = (BASE - {"scripts/ag_sessions.py"}) | EXTRA | {
    "LICENSE", "scripts/links.py", "scripts/scope_check.py", "tests/scope_test.py"}
EXEC = {"scripts/hrelay.py", "scripts/hrelay_mcp.py"}
SKILL = "skills/harness-relay/"
RECEIPT = "receipt.json"
HEX = re.compile("[0-9a-f]{64}")
MAX_BYTES = 8 * 1024 * 1024


class Problem(Exception):
    pass


def check(ok, msg):
    if not ok:
        raise Problem(msg)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def present(path):
    return os.path.lexists(path)


def regular(path):
    return stat.S_ISREG(path.lstat().st_mode)


def inspect_package(data, executables):
    check(SUM in data, "missing SHA256SUMS.txt")
    old = sha(data[SUM]) == OLD_SUM
    names = BASE if old else FILES
    check(set(data) == names | {SUM}, "package inventory mismatch")
    check(executables == EXEC, "wrong executable flags")
    seen = set()
    for line in data[SUM].decode().splitlines():
        digest, sep, name = line.partition("  ")
        check(sep and name in names and name not in seen, "invalid or duplicate manifest path")
        check(sha(data[name]) == digest, "checksum mismatch: " + name)
        seen.add(name)
    check(seen == names, "incomplete checksum list")
    if not old:
        check(sha(data["LICENSE"]) == LICENSE_SHA, "license mismatch")
        for name in ("setup.py", "scripts/relay_core.py"):
            check(('VERSION = "' + VERSION + '"').encode() in data[name], "wrong version: " + name)
    return LEGACY if old else VERSION


def from_directory(folder):
    data, execute = {}, set()
    dirs = {p for name in FILES for p in Path(name).parents}
    for p in folder.rglob("*"):
        check(not p.is_symlink(), "symlink in package")
        if p.is_dir():
            check(p.relative_to(folder) in dirs, "unexpected directory in package")
            continue
        key = p.relative_to(folder).as_posix()
        check(key in FILES | {SUM} and regular(p) and p.stat().st_size < MAX_BYTES,
              "unexpected package entry: " + key)
        data[key] = p.read_bytes()
        if p.stat().st_mode & 0o111:
            execute.add(key)
    return inspect_package(data, execute), data


def from_archive(archive):
    # Never extract user-controlled paths. Rebuild only known, verified regular files.
    check(regular(archive), "expected a regular tar archive")
    data, execute, seen = {}, set(), set()
    allowed_dirs = {str(p) for name in FILES for p in (PurePosixPath("harness-relay") / name).parents}
    total = 0
    with tarfile.open(archive, "r|gz") as tf:
        for m in tf:
            check(m.name not in seen and not m.issparse() and not m.mode & 0o7000,
                  "duplicate or special archive entry")
            seen.add(m.name)
            if m.isdir():
                check(m.name in allowed_dirs - {"."} and not m.size, "unexpected archive directory")
                continue
            total += m.size
            key = m.name.removeprefix("harness-relay/")
            check(m.isfile() and m.name == "harness-relay/" + key and key in BASE | FILES | {SUM}
                  and 0 <= m.size <= total <= MAX_BYTES, "invalid archive entry")
            data[key] = tf.extractfile(m).read()
            if m.mode & 0o111:
                execute.add(key)
    return inspect_package(data, execute), data


def private_dir(path):
    st = path.lstat()
    check(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077,
          "expected a private owned directory (0700): " + str(path))


def target(raw):
    path = Path(raw).expanduser()
    check(path.is_absolute() and ".." not in path.parts and not path.is_symlink()
          and not any(ord(c) < 32 for c in str(path)), "use a dedicated absolute --root without links")
    for ancestor in path.parents:
        if ancestor not in (Path("/tmp"), Path("/var"), Path("/etc")):
            check(not ancestor.is_symlink(), "symlink in --root ancestry")
    path = path.resolve()
    protected = (Path.home()/".local/share/harness-relay", Path.home()/".agents/skills/harness-relay")
    check(all(path != d and d not in path.parents for d in protected), "choose a separate profile")
    check(path != Path.home() and path not in HERE.parents and path != HERE and HERE not in path.parents,
          "keep the installation separate from the home and source directories")
    if present(path):
        private_dir(path)
        check(all(p.name in {"var", "versions", "current", "disabled", ".switch"} for p in path.iterdir()),
              "unknown files in profile; choose a dedicated --root")
        for name in ("var", "versions"):
            if present(path / name):
                private_dir(path / name)
    return path


def load_slot(root, key):
    check(isinstance(key, str) and HEX.fullmatch(key), "invalid slot name")
    folder = root / "versions" / key
    private_dir(folder)
    record = folder / RECEIPT
    check(regular(record), "unmanaged slot; inspect before continuing")
    raw = record.read_bytes()
    check(sha(raw) == key, "changed ownership record")
    rec = json.loads(raw)
    check(rec["root"] == str(root) and rec["version"] in (VERSION, "0.2.2.2", "0.2.2.1", "0.2.2.0", "0.2.1.0", "0.2.0.1", "0.2.0.0", "0.1.5.0", LEGACY)
          and set(rec["hosts"]) <= set(HOSTS), "wrong installation owner or version")
    for name in rec["files"]:
        check(name in OWNED, "unexpected ownership entry")
    expected = {"sha256": LICENSE_SHA, "mode": 0o600}
    if rec["version"] in (VERSION, "0.2.2.2"):
        check(rec["files"].get(SKILL + "LICENSE") == expected, "missing license record")
    else:
        check(SKILL + "LICENSE" not in rec["files"], "unexpected legacy license record")
    if "runtime.py.LICENSE" in rec["files"]:
        check(rec["version"] == LEGACY and rec["files"]["runtime.py.LICENSE"] == expected,
              "invalid bootstrap license record")
    return rec


def pointer(root):
    links = [root / x for x in ("current", "disabled") if present(root / x)]
    check(len(links) <= 1, "conflicting activation pointers")
    if not links:
        return None, None
    link = links[0]
    check(link.is_symlink(), "unmanaged activation path")
    name = os.readlink(link)
    check(re.fullmatch(r"versions/[0-9a-f]{64}", name), "invalid activation pointer")
    key = name.split("/")[1]
    load_slot(root, key)
    return link.name, key


def digest(data, mode):
    return {"sha256": sha(data), "mode": mode}


def differences(folder, rec):
    changed, missing = [], []
    files = rec["files"]
    for p in folder.rglob("*"):
        check(not p.is_symlink(), "link inside managed slot")
        if not p.is_dir():
            check(regular(p), "special file inside managed slot")
            k = p.relative_to(folder).as_posix()
            if k not in files and k != RECEIPT:
                changed.append(k)
    for name, expected in files.items():
        p = folder / name
        if not present(p):
            missing.append(name)
        elif not regular(p) or digest(p.read_bytes(), stat.S_IMODE(p.stat().st_mode)) != expected:
            changed.append(name)
    return sorted(changed), sorted(missing)


def intact(root, key):
    rec = load_slot(root, key)
    changed, missing = differences(root / "versions" / key, rec)
    check(not changed and not missing, "changed or missing files; preserve edits before switching: "
          + ", ".join((changed + missing)[:4]))
    return rec


ENTRY = {"hrelay": "cli", "hrelay-mcp": "mcp", "hrelay-ag": "ag"}
OWNED = {SKILL + k for k in BASE | FILES | {SUM}} | {"bin/" + k for k in ENTRY} | {
    "runtime.py", "runtime.py.LICENSE", "connect/mcp.json", "connect/sidecar.json", "connect/dsh.json"}


def build(root, package, hosts, previous):
    version, data = package
    exe = os.path.abspath(sys.executable)
    current = root / "current"
    files = {SKILL + k: (v, 0o700 if k in EXEC else 0o600) for k, v in data.items()}
    # The bootstrap lives outside the archived product, including for the 0.1.4.0 fixture.
    files["runtime.py"] = ((HERE / "scripts/installed.py").read_bytes(), 0o600)
    if version == LEGACY:
        files["runtime.py.LICENSE"] = ((HERE / "LICENSE").read_bytes(), 0o600)
    for name, endpoint in ENTRY.items():
        if endpoint == "ag" and "ag" not in hosts:
            continue
        cmd = shlex.join([exe, "-IB", str(current / "runtime.py"), endpoint])
        files["bin/" + name] = (('#!/bin/sh\nexec ' + cmd + ' "$@"\n').encode(), 0o700)
    def connect(key, value):
        files["connect/" + key + ".json"] = (encoded(value), 0o600)
    connect("mcp", {"command": str(current / "bin/hrelay-mcp"), "args": []})
    if "ag" in hosts:
        connect("sidecar", {"display_name": "Harness Relay", "description": "Local hrelay receiver",
                "command": exe, "args": ["-IB", str(current / "runtime.py"), "ag"],
                "restart_policy": "on-failure"})
    if "dsh" in hosts:
        connect("dsh", {"entry": str(current / SKILL / "adapters/dsh-desktop/index.mjs"),
                        "enabled": False})
    meta = {"version": version, "hosts": sorted(hosts), "python": exe, "root": str(root),
            "previous": previous, "files": {k: digest(*v) for k, v in files.items()}}
    files[RECEIPT] = (encoded(meta), 0o600)
    return sha(files[RECEIPT][0]), files, meta


def write_new(path, data, mode):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data)
        os.fchmod(f.fileno(), mode)
        f.flush()
        os.fsync(f.fileno())


def prepare_slot(root, key, files):
    folder = root / "versions" / key
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_dir(folder)
    if not present(folder / RECEIPT):
        check(not any(folder.iterdir()), "unrecognized incomplete installation")
        write_new(folder / RECEIPT, *files[RECEIPT])
    rec = load_slot(root, key)
    modified, missing = differences(folder, rec)
    check(not modified, "conflicting files in the candidate slot")
    # Resume only the missing files of the same verified, inactive candidate.
    for name in missing:
        write_new(folder / name, *files[name])
    intact(root, key)


def busy(root):
    var = root / "var"
    if var.is_dir() and any(var.glob("*.sock")):
        return True
    if not root.exists():
        return False
    try:
        with directory_lock(root):
            return False
    except BlockingIOError:
        return True


@contextlib.contextmanager
def directory_lock(root):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def links_for(hosts):
    steps = ["Use current/bin/hrelay and current/skills/harness-relay. "
             "Merge only the new MCP entry from current/connect/mcp.json after approval. "
             "Plain stdio supports diagnostics; a trusted host must bind each call."]
    if "codex" in hosts:
        steps.append("Codex: check CLI queue support and use the original approved thread.")
    if "ag" in hosts:
        steps.append("AG: register current/connect/sidecar.json under a free automation name. "
                     "Start it in Antigravity, then run doctor again.")
    if "dsh" in hosts:
        steps.append("DSH: ordinary receive is one-shot. Wake needs an approved adapter "
                     "and a separate grant; see current/connect/dsh.json and README.")
    return steps


def receiver_state(root):
    path = root / "var/ag.sock"
    if not present(path):
        return "offline"
    st = path.lstat()
    if not stat.S_ISSOCK(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        return "unsafe"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(1)
            client.connect(str(path))
            client.sendall(b'{"op":"status"}\n')
            value = client.makefile("rb").readline(4096)
        data = json.loads(value)
        if not isinstance(data, dict) or not data.get("online"):
            return "offline"
        if data.get("handoff") != 1 or type(data.get("link")) is not int or data["link"] != 1 or not data.get("instance"):
            return "outdated"
        return "ready" if data.get("agentapi") else "not-ready"
    except (OSError, ValueError):
        return "unreachable"


def doctor(root, state, key, selected):
    rec = intact(root, key) if key else {}
    hosts = set(selected or rec.get("hosts", HOSTS))
    warnings = []
    checks = {"python": sys.version.split()[0], "profile": state or "absent",
              "cli": "installed" if state == "current" else "inactive",
              "mcp": "unbound", "transport": "not-tested"}
    if not key:
        warnings.append("No installation. Preview install with --host.")
    if state == "disabled":
        warnings.append("Disabled. Use install with the same package to enable again.")
    if rec and not os.access(rec["python"], os.X_OK):
        warnings.append("Missing installed interpreter. Restore it or reinstall using a supported Python.")
    parent = next(p for p in (root, *root.parents) if p.exists())
    checks["target_writable"] = parent.is_dir() and os.access(parent, os.W_OK | os.X_OK)
    # A local access check cannot predict the host's decision on a later command.
    checks["execution"] = dict(source="doctor/os.access", target=str(parent),
                               observed_at=int(time.time()), turn_permissions="unknown",
                               command_approval="unknown")
    if not checks["target_writable"]:
        warnings.append("Choose a writable, dedicated private root.")
    for host in sorted(hosts):
        if host not in rec.get("hosts", ()):
            warnings.append("Not selected: " + host + ". Preview install --host " + host + ".")
        if host == "codex":
            ok = bool(shutil.which("codex") or os.access(
                "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex", os.X_OK))
        elif host == "ag":
            ok = os.access(Path.home()/".gemini/antigravity/bin/agentapi", os.X_OK)
            checks["ag_receiver"] = receiver_state(root)
            if checks["ag_receiver"] != "ready":
                warnings.append("AG receiver " + checks["ag_receiver"] +
                                ". Check this profile's registered component; reload only if authorized.")
        else:
            ok = Path("/Applications/DSH Desktop.app").is_dir()
            checks["dsh_wake"] = "not-verified"
        checks[host] = "found" if ok else "not-found"
        if not ok:
            warnings.append("Check the installation and PATH for " + host + ".")
    for host, name in (("ag", "ag.sock"), ("dsh", "ds-"+"0"*36+".sock")):
        if host in hosts and len(os.fsencode(root/"var"/name)) >= 104:
            warnings.append("Use a shorter profile path for " + host + " Unix sockets.")
    if present(root / ".switch"):
        warnings.append("Unfinished switch. Repeat the same plan before any other change.")
    return dict(version=rec.get("version"), checks=checks, hosts=sorted(hosts),
                warnings=warnings, steps=links_for(hosts))


def removable(root):
    remove, keep = [], []
    slots = root / "versions"
    if slots.is_dir():
        for folder in sorted(slots.iterdir()):
            rec = load_slot(root, folder.name)
            changed, missing = differences(folder, rec)
            keep.extend(folder / k for k in changed)
            for k in rec["files"]:
                if k in (SKILL + "LICENSE", "runtime.py.LICENSE"):
                    check(k not in changed and k not in missing, "restore original license before uninstall")
                    if changed:
                        keep.append(folder / k)
                        continue
                if k not in changed and k not in missing:
                    remove.append(folder / k)
            if not changed:
                remove.append(folder / RECEIPT)
            else:
                keep.append(folder / RECEIPT)
    return remove, keep


def empty_parents(path, root):
    while path != root:
        try:
            path.rmdir()
        except OSError:
            break
        path = path.parent


def retire_links(root, apply):
    """Uninstall clears active permission, never aliases or message history."""
    path = root / "var/routes.sqlite3"
    if not present(path):
        return False
    check(regular(path) and path.stat().st_uid == os.getuid(), "invalid profile ledger")
    with path.open("rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            return False  # preserve opaque legacy data
    mode = "rw" if apply else "ro"
    with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=" + mode)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='links'").fetchone():
            return False
        if not db.execute("SELECT 1 FROM links WHERE state!='revoked'").fetchone():
            return False
        if apply:
            with db:
                db.execute("UPDATE links SET state='revoked',revision=lower(hex(randomblob(16))) "
                           "WHERE state!='revoked'")
        return True


def transition(args, root, state, key, package, apply):
    op = args.operation
    result = {"apply": apply, "changes": [], "kept": [], "previous": key,
              "profile": state or "absent", "steps": []}
    changes = result["changes"]
    tmp = root / ".switch"
    active = root / "current"
    disabled = root / "disabled"
    if op == "uninstall":
        check(not present(tmp), "finish the interrupted switch first")
        remove, keep = removable(root)
        result["kept"] = [str(f.relative_to(root)) for f in keep]
        if present(root/"var"):
            result["kept"].append("var/")
        if retire_links(root, apply):
            changes.append("revoke remaining Links; keep aliases and history")
        if state:
            changes.append("detach " + state)
        changes += ["remove " + str(f.relative_to(root)) for f in remove]
        if apply:
            if state:
                (root / state).unlink()
            for f in remove:
                f.unlink()
                empty_parents(f.parent, root)
            result["profile"] = "absent"
        result["steps"] = ["Remove only the host registrations created for this profile. Keep user data."]
        return result
    prior = intact(root, key) if key else None
    if prior:
        result["previous_version"] = prior["version"]
    if op == "disable":
        check(not present(tmp), "finish the interrupted switch first")
        if state == "current":
            changes.append("detach current; keep all files")
            if apply:
                active.rename(disabled)
                result["profile"] = "disabled"
        return result
    if op == "rollback":
        check(state == "current" and prior.get("previous"), "no active rollback target")
        new = prior["previous"]
        record = intact(root, new)
        check(record["version"] == VERSION,
              "rollback blocked: previous version cannot enforce Link; disable this profile instead")
        files = None
    else:
        version, data = package
        check(version == VERSION or (state is None and not present(root / "var")),
              "pre-Link archives require an empty isolated profile")
        if op == "upgrade":
            check(state == "current", "upgrade needs an active profile")
            check(version == VERSION, "use rollback to restore a prior version")
            check(not args.host, "upgrade keeps selected hosts")
        elif prior:
            check(prior["version"] == version, "use upgrade or rollback to change versions")
        selected = set(args.host or []) | set(prior["hosts"] if prior else ())
        check(selected, "choose at least one --host")
        for host, name in (("ag", "ag.sock"), ("dsh", "ds-" + "0"*36 + ".sock")):
            if host in selected:
                check(len(os.fsencode(root/"var"/name)) < 104,
                      "choose a shorter --root for " + host + " sockets")
        oldkey = key if prior and prior["version"] != version else (prior or {}).get("previous")
        new, files, record = build(root, package, selected, oldkey)
        if prior and prior["version"] == version:
            check(prior["python"] == record["python"], "interpreter differs; use the original Python")
            for k, item in prior["files"].items():
                check(record["files"].get(k) == item, "same-version file conflict: " + k)
        dest = root / "versions" / new
        if present(dest):
            private_dir(dest)
            if any(dest.iterdir()):
                changed, _ = differences(dest, load_slot(root, new))
                check(not changed, "changed files in target slot")
    result.update(target=new, version=record["version"], hosts=record["hosts"],
                  steps=links_for(record["hosts"]))
    if state == "disabled":
        check(new == key, "enable this profile first, then add another host")
    if new == key and state == "current":
        check(not present(tmp), "finish the interrupted switch first")
        return result
    if present(tmp):
        check(tmp.is_symlink() and os.readlink(tmp) == "versions/" + new,
              "conflicting switch; inspect the interrupted operation")
    if files is not None:
        folder = root / "versions" / new
        missing = [f for f in files if not present(folder/f)]
        changes.extend("create versions/" + new + "/" + f for f in sorted(missing))
    changes.append("activate " + new + " (previous " + (key or "none") + ")")
    if apply:
        if files is not None:
            prepare_slot(root, new, files)
        if state == "disabled":
            disabled.rename(active)
        else:
            if not present(tmp):
                tmp.symlink_to("versions/" + new)
            os.replace(tmp, active)
        result["profile"] = "current"
    return result


def operate(args):
    check(sys.version_info >= (3, 10), "Python 3.10+ required")
    op = args.operation
    check(not args.apply or op not in ("doctor", "verify"), "read-only command")
    check(not args.archive or op in ("verify","install","upgrade"), "unexpected --archive")
    check(not args.host or op in ("doctor","install"), "unexpected --host")
    current = from_directory(HERE)
    check(current[0] == VERSION, "invalid bootstrap package")
    package = from_archive(args.archive) if args.archive else current
    if package[0] == VERSION:
        check(package[1][SUM] == current[1][SUM], "archive differs from the trusted installer")
    if op == "verify":
        return {"version":package[0], "files":len(package[1]), "manifest":"ok"}
    root = target(args.root)
    state, key = pointer(root)
    if op == "doctor":
        result = doctor(root, state, key, args.host)
    else:
        check(not busy(root), "profile in use; stop only its authorized components first")
        result = transition(args, root, state, key, package, False)
        if args.apply and result["changes"]:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            private_dir(root)
            with directory_lock(root):
                check(target(str(root)) == root, "profile changed")
                check(pointer(root) == (state,key), "installation changed; review again")
                check(not any((root/"var").glob("*.sock")), "receiver in use")
                result = transition(args, root, state, key, package, True)
    return {"root":str(root), **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["verify", "doctor", "install", "upgrade", "rollback",
                                              "disable", "uninstall"])
    parser.add_argument("--host", action="append", choices=HOSTS)
    parser.add_argument("--root", default=str(Path.home()/".local/opt/hrelay"))
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        result = {"ok": True, "operation":args.operation, **operate(args)}
    except (ValueError, Problem, OSError, KeyError, TypeError, tarfile.TarError, EOFError, sqlite3.Error) as exc:
        result = {"ok":False, "operation":args.operation, "error":str(exc)}
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        for name, value in result.items():
            if isinstance(value, list):
                print(name, len(value))
                for item in value:
                    print("  ", item)
            else:
                print(name, value)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
