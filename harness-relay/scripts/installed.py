"""Bootstrap for a setup.py managed profile, never a proxy for caller identity."""
import fcntl
import json
import os
from pathlib import Path
import runpy
import sys


def main():
    slot = Path(__file__).resolve().parent
    root = slot.parent.parent
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("hrelay: maintenance in progress")
        if not (root/"current").is_symlink() or (root/"current").resolve() != slot:
            sys.exit("hrelay: inactive profile")
        os.umask(0o077)
        rec = json.loads((slot/"receipt.json").read_bytes())
        if rec["root"] != str(root):
            sys.exit("hrelay: wrong profile")
        endpoint = sys.argv.pop(1)
        if endpoint == "cli" and sys.argv[1:] == ["--version"]:
            print(rec["version"])
            return
        if endpoint == "ag" and "ag" not in rec["hosts"]:
            sys.exit("hrelay: AG receiver not selected")
        script = {"cli": "hrelay.py", "mcp": "hrelay_mcp.py", "ag": "ag_host.py"}[endpoint]
        folder = slot/"skills/harness-relay/scripts"
        sys.path.insert(0, str(folder))
        import relay_core
        # Profile data stays separate from host discovery and the actual user's HOME.
        relay_core.STATE = root/"var"
        relay_core.SOCK = relay_core.STATE/"ag.sock"
        if relay_core.STATE.is_symlink():
            sys.exit("hrelay: invalid profile state")
        runpy.run_path(str(folder / script), run_name="__main__")
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
