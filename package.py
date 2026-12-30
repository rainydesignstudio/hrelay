"""Maintainer commands. Only the committed harness-relay tree can be exported."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
SRC = ROOT / "harness-relay"
spec = importlib.util.spec_from_file_location("installer", SRC / "setup.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
check = installer.check


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def check_license():
    a, b = ROOT / "LICENSE", SRC / "LICENSE"
    check(installer.regular(a) and installer.regular(b)
          and a.read_bytes() == b.read_bytes()
          and installer.sha(b.read_bytes()) == installer.LICENSE_SHA, "license mismatch")


def manifest():
    check_license()
    present = {p.relative_to(SRC).as_posix() for p in SRC.rglob("*") if not p.is_dir()}
    check(not any(p.is_symlink() for p in SRC.rglob("*")), "unexpected link")
    check(present - {installer.SUM} == installer.FILES, "source inventory mismatch")
    lines = []
    for k in sorted(installer.FILES):
        f = SRC / k
        check(installer.regular(f) and bool(f.stat().st_mode & 0o111) == (k in installer.EXEC),
              "unexpected type or mode: " + k)
        lines.append(installer.sha(f.read_bytes()) + "  " + k + "\n")
    (SRC / installer.SUM).write_text("".join(lines), encoding="utf-8")
    print(installer.from_directory(SRC)[0], len(lines), "files checked")


def package(commit, out, system):
    check(re.fullmatch(r"[0-9a-f]{40}", commit), "supply a full fixed commit")
    check(git("rev-parse", "--show-toplevel").decode().strip() == str(ROOT), "wrong repository")
    check(git("rev-parse", "--verify", commit + "^{commit}").decode().strip() == commit,
          "expected commit object")
    check_license()
    for path in ("LICENSE", "harness-relay/LICENSE", "package.py", "harness-relay/setup.py"):
        check(git("ls-tree", commit, "--", path).startswith(b"100644 blob ")
              and git("show", commit + ":" + path) == (ROOT / path).read_bytes(),
              "source mismatch: " + path)
    check(out.is_absolute() and out.is_dir() and not out.is_symlink(), "choose an existing output directory")
    name = "harness-relay-" + system + "-" + installer.VERSION
    paths = [out / (name + ext) for ext in (".tar.gz", ".sha256", ".json")]
    check(not any(os.path.lexists(p) for p in paths), "output already exists")
    records = git("ls-tree", "-r", "-z", commit + ":harness-relay").split(b"\0")[:-1]
    tracked = {line.split(b"\t",1)[1].decode():line[:6] for line in records}
    check(set(tracked) == installer.FILES | {installer.SUM}, "unexpected Git member")
    for k, mode in tracked.items():
        check(mode == (b"100755" if k in installer.EXEC else b"100644"), "wrong Git mode: " + k)
    with tempfile.TemporaryDirectory(dir=out) as stage:
        f = Path(stage)/paths[0].name
        git("archive", "--format=tar.gz", "--output="+str(f), commit, "harness-relay/")
        version, data = installer.from_archive(f)
        check(version == installer.VERSION, "unexpected version")
        for k in tracked:
            check(data[k] == git("show", commit+":harness-relay/"+k), "archive mismatch: "+k)
            check(not re.search(rb"/Users/[^/\s]+/|-----BEGIN [A-Z ]*PRIVATE KEY-----",data[k]),
                  "inspect private path or key: " + k)
        digest = installer.sha(f.read_bytes())
        audit = dict(commit=commit, version=version, system=system,
                     tree=git("rev-parse", commit+":harness-relay").decode().strip(),
                     sha256=digest, files=len(data), bytes=f.stat().st_size)
        os.link(f,paths[0])
        with paths[1].open("x") as outsum:
            outsum.write(digest + "  " + f.name + "\n")
        with paths[2].open("xb") as meta:
            meta.write(installer.encoded(audit))
        print(json.dumps(audit))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd",required=True)
    sub.add_parser("manifest")
    build = sub.add_parser("build")
    build.add_argument("commit")
    build.add_argument("out",type=Path)
    build.add_argument("--system", choices=("macos","windows","linux-arm64"), default="macos")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.cmd == "manifest":
            manifest()
        else:
            package(args.commit,args.out,args.system)
    except (installer.Problem, OSError, subprocess.CalledProcessError) as e:
        sys.exit(str(e))
