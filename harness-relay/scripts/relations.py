"""One non-message authority for every mode in an installation."""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import modes
from relay_core import RelayError, require, valid_for

FILE = "relations.json"
ALIAS = re.compile(r"[\w.-]{1,64}")


def selected(root):
    # Separate DSH wake stores and pre-mode, read-only ledgers retain their own schema.
    return (os.path.lexists(root/FILE) or os.path.lexists(root/modes.CONFIG)
            or (root.name == "var" and os.path.lexists(root.parent/"current")))


def directory(db):
    if isinstance(db, Path):
        return db
    path = db.execute("PRAGMA database_list").fetchone()[2]
    if path:
        root = Path(path).parent
        if selected(root):
            return root
    return None


def empty():
    return dict(schema=1, instance=uuid.uuid4().hex, aliases={}, links={})


def validate(data):
    require(set(data) == {"schema", "instance", "aliases", "links"}
            and isinstance(data["aliases"], dict) and isinstance(data["links"], dict),
            "invalid relation profile")

    def token(s):
        return isinstance(s, str) and re.fullmatch("[a-f0-9]{32}", s)

    require(token(data["instance"]), "bad profile instance")
    for alias, uid in data["aliases"].items():
        host, _, key = alias.partition(":@")
        require(ALIAS.fullmatch(key) and valid_for(host, uid), "invalid registered address")
    for key, row in data["links"].items():
        a, _, b = key.partition(" ")
        require(modes.address(a) < modes.address(b) and a.split(":")[0] != b.split(":")[0]
                and type(row) is list and len(row) == 3
                and row[0] in ("enabled","paused","revoked") and token(row[1]) and token(row[2]),
                "invalid Link data")
    return data


def load(root):
    try:
        return validate(modes.read(root/FILE))
    except (OSError, ValueError, RelayError, RecursionError) as exc:
        raise RelayError("missing or invalid relations.json; stop and recover",
                         code="STORE_INVALID") from exc


def save(root, data):
    modes.replace(root/FILE, validate(data))


def snapshot(db):
    """Copy only verified legacy controls. Do not infer Links from message history."""
    data = empty()
    names = {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "aliases" in names:
        for host, key, uid in db.execute("SELECT host,key,uid FROM aliases"):
            require(isinstance(host,str) and isinstance(key,str), "bad legacy alias")
            data["aliases"][host + ":@" + key] = uid
    if "links" in names:
        for a,b,status,gen,rev in db.execute("SELECT a,b,state,generation,revision FROM links"):
            data["links"][a+" "+b] = [status,gen,rev]
    return validate(data)


def register(root, src, key, remove=False):
    host, uid = src
    require(ALIAS.fullmatch(key) and valid_for(host,uid), "invalid alias")
    alias = host + ":@" + key
    with modes.locked(root):
        data = load(root)
        prev = data["aliases"].get(alias)
        if remove:
            require(prev == uid, "alias is absent or belongs to another session")
            del data["aliases"][alias]
        else:
            require(prev in (None,uid), "alias already owned by another session")
            data["aliases"][alias] = uid
        save(root, data)
    return dict(action="unregister" if remove else "register", alias=alias, address=":".join(src))


def resolve(data, name):
    if ":@" not in name:
        return modes.address(name)
    uid = data["aliases"].get(name)
    require(uid, "unregistered alias")
    return name.split(":")[0] + ":" + uid


def change(root, action, addresses, confirmation, pair, notice):
    with modes.locked(root):
        data = load(root)
        a,b = pair(*(resolve(data, x) for x in addresses))
        key = a+" "+b
        state,gen,rev = data["links"].get(key, ("off","",""))
        out = dict(pair=[a,b], state=state, changed=False)
        if action == "enable":
            modes.load(root)
            if state == "enabled":
                require(confirmation is None, "pair already active")
                return out
            fields = [str(root.resolve()),data["instance"],a,b,state,rev]
            token = hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:24]
            if confirmation is None:
                return dict(out, warning=notice, confirm=token)
            require(confirmation == token, "Link changed: review both full addresses again")
            if state != "paused":
                gen = uuid.uuid4().hex
            state = "enabled"
        else:
            # A stop invalidates even an outstanding first enable or resume.
            gen = gen or uuid.uuid4().hex
            state = "paused" if action == "pause" and state in ("paused","enabled") else "revoked"
        data["links"][key] = [state, gen, uuid.uuid4().hex]
        save(root, data)
        return dict(out, state=state, changed=state!=out["state"])


def retire(root, apply):
    if not selected(root):
        return False
    with modes.locked(root) if apply else nullcontext():
        data = load(root)
        for row in data["links"].values():
            row[0], row[2] = "revoked", uuid.uuid4().hex
        if apply:
            data["instance"] = uuid.uuid4().hex
            save(root, data)
        return bool(data["links"])
