#!/usr/bin/env python3
"""Offline hrelay package check and per-user installation. No network or daemon."""
import argparse
import contextlib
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

VERSION = "0.2.8.1"
LICENSE_SHA = "4123a8a01606e7284ab7e4edd83e2721c4a24cc5947323e40f4b5d1f50a2b3e7"
LEGACY = "0.1.4.0"
LINK_BASE = "0.2.3.0"
LINK_BASE_SUM = "9f1a236345522a77336cc78b04aa5aeb08a40b937560c0de3c17f13a8f85d93e"
OLD_SUM = "fcca468130c09267872c35ba287816ebfaaf4675729be39b08e569e4ae18ed5b"
HERE = Path(__file__).resolve().parent
SUM = "SHA256SUMS.txt"
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE / "scripts"))
import local_platform as local
import modes
import relations
from relay_core import RelayError

HOSTS = ("codex", "ag", "dsh")
FIRST_MODES = "0.2.8.0"
MODE_VERSIONS = (FIRST_MODES, VERSION)
KNOWN_MANIFESTS = {
    LINK_BASE: LINK_BASE_SUM,
    "0.2.6.1": "1104e0c95dee8787a77cfffd456c0c13833535b6bed780f16139eb4388ddf179",
    "0.2.7.1": "b0e80c2d3cd3df9c11f5b1ab41bd75afe2ec8be4fbc3ad2f5c2d68b731227279",
    FIRST_MODES: "cc8be25602a7252ec688ce9766d203654bb0a170f25fb3da2f7b0e2a23ebf814",
    "0.2.7.0": "f4ce868012783cea0c28ef175c5104a8393ebeb52ea456d9079d012183bd7cd9",
    "0.2.6.0": "e1c7b870a01e2ca3c3fb441d955fbaf686bb24a894e66b6c99fbb8b5722c9b78",
    "0.2.5.0": "ee1da6008ea147c53d370e87f780127b7bd5c3b3a1489f3b1e091c686e041bbe",
    "0.2.4.0": "3ac5cd181787f18af9c96fe9a495286bc4bcab797846e835cb6604fa4948bdc0",
}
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
CLASSIC_FILES = FILES.copy()
FILES.update({"scripts/local_platform.py", "scripts/win_native.py", "tests/portable_test.py"})
INVENTORIES = {LINK_BASE: CLASSIC_FILES, "0.2.4.0": CLASSIC_FILES, "0.2.5.0": FILES.copy()}
FILES.update({"scripts/pairing.py", "scripts/peer_wire.py", "tests/pair_test.py"})
INVENTORIES.update({v: FILES.copy() for v in ("0.2.6.0", "0.2.6.1")})
FILES.add("tests/native_test.py")
INVENTORIES.update({v: FILES.copy() for v in ("0.2.7.0", "0.2.7.1")})
FILES.update({"scripts/modes.py", "scripts/relations.py", "scripts/lite.py", "tests/modes_test.py"})
INVENTORIES[FIRST_MODES] = FILES.copy()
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
    return stat.S_ISREG(path.lstat().st_mode) and not local.redirected(path)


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
        check(not local.redirected(p), "symlink in package")
        if p.is_dir():
            check(p.relative_to(folder) in dirs, "unexpected directory in package")
            continue
        key = p.relative_to(folder).as_posix()
        check(key in FILES | {SUM} and regular(p) and p.stat().st_size < MAX_BYTES,
              "unexpected package entry: " + key)
        data[key] = p.read_bytes()
        if (key in EXEC if local.WINDOWS else p.stat().st_mode & 0o111):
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
    check(local.owned(path, stat.S_ISDIR),
          "expected a private owned directory (0700): " + str(path))


def target(raw):
    path = Path(raw).expanduser()
    check(path.is_absolute() and ".." not in path.parts and not local.redirected(path)
          and not any(ord(c) < 32 for c in str(path)), "use a dedicated absolute --root without links")
    for ancestor in path.parents:
        if ancestor not in (Path("/tmp"), Path("/var"), Path("/etc")):
            check(not local.redirected(ancestor), "symlink in --root ancestry")
    if local.WINDOWS:
        check(re.fullmatch(r"[a-zA-Z]:", path.drive) and
              all(":" not in part and not part.endswith((" ", ".")) for part in path.parts[1:]),
              "choose a local drive and a normal directory")
    path = path.resolve()
    protected = (Path.home()/".local/share/harness-relay", Path.home()/".agents/skills/harness-relay")
    check(all(path != d and d not in path.parents for d in protected), "choose a separate profile")
    check(path != Path.home() and path not in HERE.parents and path != HERE and HERE not in path.parents,
          "keep the installation separate from the home and source directories")
    if present(path):
        private_dir(path)
        allowed = {"var", "versions", "current", "disabled", ".switch"}
        if local.WINDOWS:
            allowed.add("maintenance.lock")
            if present(path/"maintenance.lock"):
                check(local.owned(path/"maintenance.lock", stat.S_ISREG), "unsafe profile lock")
        check(all(p.name in allowed for p in path.iterdir()),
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
    check(local.owned(record, stat.S_ISREG, private=False), "unsafe ownership record")
    raw = record.read_bytes()
    check(sha(raw) == key, "changed ownership record")
    rec = json.loads(raw)
    check(rec["root"] == str(root) and rec["version"] in (VERSION, *KNOWN_MANIFESTS, "0.2.2.2", "0.2.2.1", "0.2.2.0", "0.2.1.0", "0.2.0.1", "0.2.0.0", "0.1.5.0", LEGACY)
          and set(rec["hosts"]) <= set(HOSTS), "wrong installation owner or version")
    for name in rec["files"]:
        check(name in OWNED, "unexpected ownership entry")
    expected = {"sha256": LICENSE_SHA, "mode": 0o600}
    if rec["version"] in (VERSION, *KNOWN_MANIFESTS):
        check(isinstance(rec["hosts"], list) and rec["hosts"] and
              sorted(set(rec["hosts"])) == rec["hosts"], "invalid host selection")
        check(isinstance(rec["python"], str) and Path(rec["python"]).is_absolute(),
              "invalid interpreter receipt")
        inventory = INVENTORIES.get(rec["version"], FILES)
        files = {SKILL + k for k in inventory | {SUM}} | {
            "runtime.py", "bin/hrelay", "bin/hrelay-mcp", "connect/mcp.json"}
        if "ag" in rec["hosts"]:
            files.update(("bin/hrelay-ag", "connect/sidecar.json"))
        if "dsh" in rec["hosts"]:
            files.add("connect/dsh.json")
        check(set(rec["files"]) == files, "incomplete managed slot inventory")
        for name, item in rec["files"].items():
            mode = 0o700 if name.startswith("bin/") or name.removeprefix(SKILL) in EXEC else 0o600
            check(isinstance(item, dict) and item.get("mode") == mode
                  and isinstance(item.get("sha256"), str) and HEX.fullmatch(item["sha256"]),
                  "invalid managed file record")
        check(rec["version"] == VERSION or rec["files"][SKILL + SUM]["sha256"] == KNOWN_MANIFESTS[rec["version"]],
              "unrecognized Link baseline")
    if rec["version"] in (VERSION, *KNOWN_MANIFESTS, "0.2.2.2"):
        check(rec["files"].get(SKILL + "LICENSE") == expected, "missing license record")
    else:
        check(SKILL + "LICENSE" not in rec["files"], "unexpected legacy license record")
    if "runtime.py.LICENSE" in rec["files"]:
        check(rec["version"] == LEGACY and rec["files"]["runtime.py.LICENSE"] == expected,
              "invalid bootstrap license record")
    return rec


def read_pointer(path):
    if local.WINDOWS:
        check(local.owned(path, stat.S_ISREG) and path.stat().st_size == 73,
              "unmanaged activation path")
        return path.read_bytes().decode("ascii")
    check(path.is_symlink(), "unmanaged activation path")
    return os.readlink(path)


def pointer(root):
    links = [root / x for x in ("current", "disabled") if present(root / x)]
    check(len(links) <= 1, "conflicting activation pointers")
    if not links:
        return None, None
    link = links[0]
    name = read_pointer(link)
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
        check(not local.redirected(p), "link inside managed slot")
        if local.WINDOWS:
            check(local.win_native.private_owner(p), "unsafe ACL in managed slot")
        if not p.is_dir():
            check(regular(p), "special file inside managed slot")
            k = p.relative_to(folder).as_posix()
            if k not in files and k != RECEIPT:
                changed.append(k)
    for name, expected in files.items():
        p = folder / name
        if not present(p):
            missing.append(name)
        elif not regular(p) or digest(p.read_bytes(), expected["mode"] if local.WINDOWS else stat.S_IMODE(p.stat().st_mode)) != expected:
            changed.append(name)
    return sorted(changed), sorted(missing)


def intact(root, key):
    rec = load_slot(root, key)
    changed, missing = differences(root / "versions" / key, rec)
    check(not changed and not missing, "changed or missing files; preserve edits before switching: "
          + ", ".join((changed + missing)[:4]))
    if rec["version"] in (VERSION, *KNOWN_MANIFESTS):
        folder = root / "versions" / key
        manifest = (folder / SKILL / SUM).read_bytes()
        expected = KNOWN_MANIFESTS.get(rec["version"]) or sha((HERE / SUM).read_bytes())
        check(sha(manifest) == expected, "wrong product manifest")
        for line in manifest.decode().splitlines():
            digest, name = line.split("  ", 1)
            check(rec["files"][SKILL + name]["sha256"] == digest, "payload disagrees with manifest")
        check(rec["files"]["runtime.py"] == rec["files"][SKILL + "scripts/installed.py"],
              "bootstrap differs from managed source")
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
        if local.WINDOWS:
            script = ("import os,sys,pathlib\n"
                      "runtime=str(pathlib.Path(__file__).resolve().parents[1]/'runtime.py')\n"
                      f"os.execv(sys.executable,[sys.executable,'-IB',runtime,'{endpoint}',*sys.argv[1:]])\n")
        else:
            script = '#!/bin/sh\nexec ' + cmd + ' "$@"\n'
        files["bin/" + name] = (script.encode(), 0o700)
    def connect(key, value):
        files["connect/" + key + ".json"] = (encoded(value), 0o600)
    def launch(endpoint):
        if local.WINDOWS:
            return {"command": exe, "args": ["-IB", str(HERE/"setup.py"), "run",
                                              "--root", str(root), "--", endpoint]}
        if endpoint == "mcp":
            return {"command": str(current / "bin/hrelay-mcp"), "args": []}
        return {"command": exe, "args": ["-IB", str(current / "runtime.py"), endpoint]}
    connect("mcp", launch("mcp"))
    if "ag" in hosts:
        connect("sidecar", {"display_name": "Harness Relay", "description": "Local hrelay receiver",
                **launch("ag"),
                "restart_policy": "on-failure"})
    if "dsh" in hosts:
        if local.WINDOWS:
            connect("dsh", {"transport": "receive-once", "peer": "ag", "wake": False})
        else:
            connect("dsh", {"entry": str(current / SKILL / "adapters/dsh-desktop/index.mjs"),
                            "enabled": False})
    meta = {"version": version, "hosts": sorted(hosts), "python": exe, "root": str(root),
            "previous": previous, "files": {k: digest(*v) for k, v in files.items()}}
    files[RECEIPT] = (encoded(meta), 0o600)
    return sha(files[RECEIPT][0]), files, meta


def write_new(path, data, mode):
    local.private_mkdir(path.parent)
    with path.open("xb") as f:
        f.write(data)
        if not local.WINDOWS:
            os.fchmod(f.fileno(), mode)
        f.flush()
        os.fsync(f.fileno())


def prepare_slot(root, key, files):
    folder = root / "versions" / key
    local.private_mkdir(folder)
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
    if not root.exists() or (local.WINDOWS and not present(root/"maintenance.lock")):
        return False
    try:
        with directory_lock(root):
            return False
    except BlockingIOError:
        return True


directory_lock = local.lock


def links_for(hosts):
    steps = ["Use current/bin/hrelay and current/skills/harness-relay. "
             "Advanced only: merge only the new MCP entry from current/connect/mcp.json after approval. "
             "Plain stdio supports diagnostics; a trusted host must bind each call."]
    if "codex" in hosts:
        steps.append("Codex: check CLI queue support and use the original approved thread.")
    if "ag" in hosts:
        steps.append("AG: register current/connect/sidecar.json under a free automation name. "
                     "Start it in Antigravity, then run doctor again.")
    if "dsh" in hosts and local.WINDOWS:
        steps.append("DSH: in Standard or Advanced, run receive --from ag:ID in the original DSH shell. No wake plugin.")
    elif "dsh" in hosts:
        steps.append("DSH: one-shot receive requires Standard or Advanced. Wake needs Advanced, an approved adapter "
                     "and a separate grant; see current/connect/dsh.json and README.")
    if local.WINDOWS:
        steps[0] = ("Keep the matching unpacked installer. Use python -IB setup.py run "
                    "--root ROOT -- cli COMMAND. Register only the selected slot config.")
    return steps


def receiver_state(root, installed_version):
    if local.WINDOWS:
        try:
            data = local.win_native.request(root/"var", {"op": "status"}, 2)
        except (OSError, EOFError, ValueError):
            return "offline"
        if (not data.get("instance") or data.get("version") != installed_version
                or data.get("link") != 1 or data.get("handoff") != 1):
            return "outdated"
        return "ready" if data.get("online") and data.get("agentapi") else "not-ready"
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
        # The 0.2.3.0 receiver has no version field. Never infer an exact
        # version for newer slots from a compatible protocol alone.
        if data.get("version", LINK_BASE) != installed_version:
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
    if rec.get("version") in MODE_VERSIONS:
        try:
            checks["default_mode"] = modes.load(root/"var")["default"]
            relations.load(root/"var")
        except RelayError:
            warnings.append("Mode or relation profile unavailable. Preserve the latest controls.")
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
            ok = bool(local.locate_codex())
        elif host == "ag":
            ok = bool(local.locate_ag())
            checks["ag_receiver"] = receiver_state(root, rec.get("version"))
            if checks["ag_receiver"] != "ready":
                warnings.append("AG receiver " + checks["ag_receiver"] +
                                ". Check this profile's registered component; reload only if authorized.")
        else:
            if local.WINDOWS:
                base = Path.home()/"AppData/Local/Programs/DSH Desktop"
                ok = local.win_native.local_program(base, base/"DSH Desktop.exe")
                checks["dsh_wake"] = "unsupported"
            else:
                ok = Path("/Applications/DSH Desktop.app").is_dir()
                checks["dsh_wake"] = "not-verified"
        checks[host] = "found" if ok else "not-found"
        if not ok:
            warnings.append("Check the installation and PATH for " + host + ".")
    for host, name in (("ag", "ag.sock"), ("dsh", "ds-"+"0"*36+".sock")):
        if not local.WINDOWS and host in hosts and len(os.fsencode(root/"var"/name)) >= 104:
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
    check(local.owned(path, stat.S_ISREG, private=False), "invalid profile ledger")
    with path.open("rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            return False  # preserve opaque legacy data
    mode = "rw" if apply else "ro"
    with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db:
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


def check_idle_ledger(root):
    """A stopped receiver alone does not settle an interrupted submission."""
    dbfile = root / "var/routes.sqlite3"
    check(not any(present(dbfile.with_name(dbfile.name + s)) for s in ("-wal", "-shm", "-journal")),
          "unsettled database; check the original operation first")
    if not present(dbfile):
        return
    check(local.owned(dbfile, stat.S_ISREG),
          "unsafe route database")
    with dbfile.open("rb") as f:
        header = f.read(20)
    check(header[:16] == b"SQLite format 3\x00" and header[18:20] == b"\x01\x01",
          "unsupported or damaged route database")
    with contextlib.closing(sqlite3.connect(dbfile.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        check(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "damaged route database")
        count, expired = db.execute(
            "SELECT count(*),sum(ts<?) FROM messages WHERE state IS NULL OR "
            "state NOT IN ('accepted','queued','delivered')", (int(time.time())-30*86400,)).fetchone()
        check(not count, f"{count} unsettled deliveries ({expired or 0} beyond retention); "
              "reconcile original records or keep this profile disabled")
        # Fail closed on incompatible Link tables, even when no rows are active.
        db.execute("SELECT a,b,state,generation,revision FROM links LIMIT 0")
        db.execute("SELECT mid,generation,revision,alias,claimed FROM link_messages LIMIT 0")


def check_peer_retired(root):
    folder = root/"var/peer"
    if not present(folder):
        return
    private_dir(folder)
    dbfile = folder/"peer.sqlite3"
    check(local.owned(dbfile,stat.S_ISREG), "unsafe peer ledger")
    check(not any(folder.glob("*.key")), "revoke the peer and retire its key first")
    with contextlib.closing(sqlite3.connect(dbfile.as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        check(db.execute("SELECT state FROM binding").fetchall()==[("revoked",)],
              "revoke the peer before changing the installation")
        check(not db.execute("SELECT 1 FROM records WHERE state NOT IN ('accepted','queued','rejected')").fetchone(),
              "unsettled peer delivery; reconcile the original IDs")


def choose_default(args):
    if args.mode:
        return args.mode
    tables = []
    for name, marker in (("README.md", "| 功能 | Lite |"), ("README.en.md", "| Feature | Lite |")):
        guide = (HERE/name).read_text(encoding="utf-8")
        start = guide.index(marker)
        tables.append(guide[start:guide.index("\n\n", start)])
    question = ("本次包含全部三档。希望默认使用哪一档？ / All modes are included. "
                "Which default should this installation use? [lite/standard/advanced]")
    if args.json or not (sys.stdin.isatty() and sys.stderr.isatty()):
        raise ChoiceRequired(tables, question)
    print(*tables, question, sep="\n\n", file=sys.stderr, flush=True)
    answer = sys.stdin.readline().strip().lower()
    check(answer in modes.CHOICES, "choose --mode lite, standard or advanced")
    args.mode = answer
    return answer


class ChoiceRequired(Problem):
    def __init__(self, tables, question):
        self.tables = tables
        super().__init__(question)


def old_controls(var, prior):
    path = var / "routes.sqlite3"
    if not present(path):
        return relations.empty()
    check(local.owned(path, stat.S_ISREG) and path.stat().st_nlink == 1, "unsafe old ledger")
    with path.open("rb") as f:
        if f.read(16) != b"SQLite format 3\0" and prior["version"] not in KNOWN_MANIFESTS:
            return relations.empty()  # historical fixture has no Link grants
    with contextlib.closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        return relations.snapshot(db)


def preferences(args, root, prior, switching, apply=False):
    """Under the maintenance lock on apply. No ledger writes or inferred grants."""
    var = root / "var"
    cfg, rel = var / modes.CONFIG, var / relations.FILE
    existing = bool(prior and prior["version"] in MODE_VERSIONS)
    upgrade = bool(prior and not existing)
    if existing or (not prior and present(cfg) and present(rel)):
        data = modes.load(var)
        controls = relations.load(var)
        if not prior:
            check(all(x[0]=="revoked" for x in controls["links"].values()),
                  "detached active Links; review the installation")
        check(not args.mode or args.mode == data["default"], "installed mode differs; use mode default")
        return data["default"]
    if upgrade:
        check(not args.mode or args.mode=="advanced", "upgrade preserves capability; change modes afterwards")
        default = "advanced"
    else:
        default = choose_default(args)
        check(not present(var/"routes.sqlite3"), "unowned ledger; preserve and inspect before installing")
    check(switching or not (present(cfg) or present(rel)), "unrecognized or incomplete profile")
    data = dict(schema=1, default=default, sessions={})
    controls = old_controls(var, prior) if upgrade else relations.empty()
    if present(cfg):
        check(modes.load(var)==data, "interrupted installation: repeat the same mode")
    present_before = present(rel)
    if present_before:
        old = relations.load(var)
        check(present(cfg) and old == dict(controls, instance=old["instance"]),
              "relations changed during switch; reconcile before activation")
    if apply:
        with modes.locked(var,create=True):
            if not present(cfg):
                modes.replace(cfg, data)
            if not present(rel):
                relations.save(var, controls)
            check(modes.load(var)==data and relations.load(var)==(old if present_before else controls),
                  "mode initialization failed")
    return default


def transition(args, root, state, key, package, apply):
    op = args.operation
    result = {"apply": apply, "changes": [], "kept": [], "previous": key,
              "profile": state or "absent", "steps": []}
    changes = result["changes"]
    tmp = root / ".switch"
    active = root / "current"
    disabled = root / "disabled"
    if op in ("uninstall","rollback","disable","upgrade"):
        check_peer_retired(root)
    if op == "uninstall":
        check(not present(tmp), "finish the interrupted switch first")
        remove, keep = removable(root)
        result["kept"] = [str(f.relative_to(root)) for f in keep]
        if present(root/"var"):
            result["kept"].append("var/")
        var = root/"var"
        controlled = present(var/relations.FILE) or present(var/modes.CONFIG)
        if key and load_slot(root,key)["version"] in MODE_VERSIONS:
            check(controlled, "control data missing; preserve the installation")
        retired = relations.retire(var,apply) if controlled and state else False
        if retire_links(root, apply) or retired:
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
        intact(root, prior["previous"])
        raise Problem("rollback blocked: no Link downgrade, including 0.2.8.0")
    else:
        version, data = package
        check(version == VERSION or (state is None and not present(root / "var")),
              "pre-Link archives require an empty isolated profile")
        if op == "upgrade":
            check(state == "current", "upgrade needs an active profile")
            check(version == VERSION, "use the current verified package")
            check(not args.host, "upgrade keeps selected hosts")
            if prior["version"] in KNOWN_MANIFESTS:
                check(prior["python"] == os.path.abspath(sys.executable),
                      "use the original Python for Link upgrade")
                check_idle_ledger(root)
        elif prior:
            check(prior["version"] == version, "use upgrade with the new package")
        selected = set(args.host or []) | set(prior["hosts"] if prior else ())
        check(selected, "choose at least one --host")
        check(not local.WINDOWS or "dsh" not in selected or "ag" in selected,
              "Windows DSH requires --host ag in the same installation")
        for host, name in (("ag", "ag.sock"), ("dsh", "ds-" + "0"*36 + ".sock")):
            if host in selected and not local.WINDOWS:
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
    if version == VERSION:
        result["default_mode"] = preferences(args,root,prior,present(tmp))
        if prior and prior["version"] == FIRST_MODES:
            changes.append("keep config.json and relations.json, including session modes and stops")
        elif prior and prior["version"] != VERSION:
            changes.append("preserve full capability as Advanced; migrate verified Links and aliases")
        elif not prior:
            changes.append("use " + result["default_mode"] + " for new requests")
        result["mode_source"] = "var/config.json"
    result.update(target=new, version=record["version"], hosts=record["hosts"],
                  steps=links_for(record["hosts"]))
    if result.get("default_mode")=="lite" and not {"codex","ag"} <= set(record["hosts"]):
        result["steps"].insert(0, "Lite exchanges require both Codex and AG. "
                               "Select both hosts or use Standard or Advanced for new requests.")
    if state == "disabled":
        check(new == key, "enable this profile first, then add another host")
    if new == key and state == "current":
        check(not present(tmp), "finish the interrupted switch first")
        return result
    if present(tmp):
        check(read_pointer(tmp) == "versions/" + new,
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
                if local.WINDOWS:
                    write_new(tmp, ("versions/" + new).encode("ascii"), 0o600)
                else:
                    tmp.symlink_to("versions/" + new)
            if version == VERSION:
                actual = preferences(args,root,prior,True,apply=True)
                check(actual == result["default_mode"], "mode changed; inspect the interrupted switch")
            os.replace(tmp, active)
        result["profile"] = "current"
    return result


def operate(args):
    check(sys.version_info >= (3, 10), "Python 3.10+ required")
    if local.WINDOWS:
        check(sys.version_info >= (3, 13), "Windows requires Python 3.13+")
        check(args.operation == "verify" or not args.archive, "use a native unpacked Windows distribution")
    op = args.operation
    check(not args.apply or op not in ("doctor", "verify"), "read-only command")
    check(not args.archive or op in ("verify","install","upgrade"), "unexpected --archive")
    check(not args.mode or op in ("install","upgrade"), "unexpected --mode")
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
    if (op=="install" and not key and package[0]==VERSION and
            not present(root/"var"/modes.CONFIG) and args.mode is None):
        args.mode = choose_default(args)
    if op == "doctor":
        result = doctor(root, state, key, args.host)
    else:
        check(not busy(root), "profile in use; stop only its authorized components first")
        result = transition(args, root, state, key, package, False)
        if args.apply and result["changes"]:
            local.private_mkdir(root)
            private_dir(root)
            if local.WINDOWS and not present(root/"maintenance.lock"):
                write_new(root/"maintenance.lock", b"", 0o600)
            with directory_lock(root):
                check(target(str(root)) == root, "profile changed")
                check(pointer(root) == (state,key), "installation changed; review again")
                check(not any((root/"var").glob("*.sock")), "receiver in use")
                result = transition(args, root, state, key, package, True)
    return {"root":str(root), **result}


def launch_windows():
    import runpy
    check(local.WINDOWS and len(sys.argv) >= 6 and sys.argv[2] == "--root"
          and sys.argv[4] == "--" and sys.argv[5] in ENTRY.values(),
          "expected run --root ROOT -- cli|ag|mcp [args...]")
    root = target(sys.argv[3])
    with local.lock(root, shared=True):
        state, key = pointer(root)
        check(state == "current", "inactive profile")
        rec = intact(root, key)
        check(rec["version"] == VERSION and rec["python"] == os.path.abspath(sys.executable),
              "use the active version and original interpreter")
        entry = root/"versions"/key/"runtime.py"
        sys.argv = [str(entry), *sys.argv[5:]]
        runpy.run_path(str(entry), run_name="__main__")


def main():
    if local.WINDOWS:
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if stream is not None:
                stream.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["run"]:
        try:
            launch_windows()
            return 0
        except (Problem, OSError, ValueError, KeyError, TypeError) as e:
            print(str(e), file=sys.stderr)
            return 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["verify", "doctor", "install", "upgrade", "rollback",
                                              "disable", "uninstall"])
    parser.add_argument("--mode",choices=modes.CHOICES,help="explicit default for a new installation")
    parser.add_argument("--host", action="append", choices=HOSTS)
    parser.add_argument("--root", default=str(Path.home()/".local/opt/hrelay"))
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        result = {"ok": True, "operation":args.operation, **operate(args)}
    except ChoiceRequired as exc:
        result = dict(ok=False,operation=args.operation,code="MODE_REQUIRED",tables=exc.tables,
                      question=str(exc),choices=list(modes.CHOICES),error="choose --mode before installation")
    except (ValueError, Problem, RelayError, OSError, KeyError, TypeError, tarfile.TarError, EOFError, sqlite3.Error) as exc:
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
