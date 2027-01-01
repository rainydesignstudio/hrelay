"""Opt-in DSH Desktop wake. Never fall back to a live route or the receive socket."""
import hashlib
import links
import json
import os
import socket
import sqlite3
import stat
import time
from pathlib import Path
from relay_core import MID, STATE, RelayError, require, receive, wire, valid_for, check_text, save_outcome


def directory(path):
    require(path, 'specify --state-dir for a scoped DSH wake')
    root = Path(path)
    require(root.is_absolute() and root.resolve() == root, 'expected absolute local state directory')
    require(not root.is_relative_to(STATE.resolve()), 'keep the default relay directory separate')
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and not info.st_mode & 0o077, 'state directory must be private')
    return root


def call(root, request):
    path = root / 'wake.sock'
    try:
        info = path.lstat()
        require(stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o077, 'unsafe wake socket')
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(8)
            s.connect(str(path))
            s.sendall(wire(request))
            answer = receive(s, 4096)
    except (ValueError, OSError) as e:
        raise RelayError('DSH wake channel unavailable', code='RECEIVER_UNAVAILABLE') from e
    if 'error' in answer:
        raise RelayError(str(answer['error'])[:80])
    return answer


def inspect(root, src, workspace, target):
    require(src[0] == 'codex' and target.startswith('dsh:'), 'expected codex to dsh')
    require(workspace and workspace.strip(), 'explicit --workspace required')
    sender = ':'.join(src)
    a = call(root, dict(op='inspect', sender=sender, workspace=workspace, target=target))
    require(all(isinstance(a.get(k), str) for k in ('target','id','title')), 'malformed wake target')
    uid = a['target'].removeprefix('dsh:')
    require(valid_for('dsh', uid) and a.get('target') == 'dsh:' + uid and
            a.get('workspace') == workspace and a.get('sender') == sender and
            a.get('state') == 'idle' and MID.fullmatch(a['id']) and
            target in (a['target'], 'dsh:' + a['title']), 'bad wake target')
    require(a.get('link')==links.PROTOCOL,'incompatible DSH receiver')
    return a


def submit(connect, root, info, text, mid, dry, alias=None):
    check_text(text)
    mid = mid or info['id']
    require(mid == info['id'], 'message id outside scope')
    scope = root / 'wake.json'
    require(scope.is_file() and not scope.is_symlink() and scope.stat().st_size < 4096,
            'invalid wake scope')
    grant = json.loads(scope.read_bytes())
    require(isinstance(grant, dict) and grant.get('id') == mid and
            grant.get('digest') == hashlib.sha256(text.encode()).hexdigest(),
            'message content outside scope')
    sender, target = info['sender'], info['target']
    import modes
    modes.advanced(STATE,sender)
    db = connect(root)
    gate=links.ticket(db,sender,target,alias=alias)
    if dry:
        return dict(info, state='dry-run', transport='wake-if-idle')
    try:
        with db:
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',
                       (mid,sender,target,None,'pending',int(time.time())))
            links.bind(db,mid,sender,target,None,alias,gate)
    except sqlite3.IntegrityError:
        raise RelayError('duplicate id; not sent; check receipt', code='DUPLICATE_ID', mid=mid)
    state = 'unknown'
    try:
        modes.advanced(STATE,sender)
        links.claim(db,mid,sender,target,None,check_only=True)
        a = call(root, dict(op='link-wake', id=mid, sender=sender, target=target,
                            workspace=info['workspace'], text=text))
        require(all(a.get(k) == v for k,v in info.items() if k != 'state') and
                a.get('state') == 'accepted' and a.get('message_id'), 'unconfirmed native receipt')
        state = 'accepted'
        return a
    except (RelayError,KeyboardInterrupt,OSError,ValueError,sqlite3.Error) as e:
        raise RelayError(f'id={mid}, delivery uncertain; do not auto-retry',
                         code='DELIVERY_UNCERTAIN', mid=mid) from e
    finally:
        save_outcome(db,mid,state)
