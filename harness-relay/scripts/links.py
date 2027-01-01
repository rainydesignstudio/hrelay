"""Local, operator-approved pairs. A Link is not a task grant or a host credential."""
from contextlib import nullcontext
import relations
import modes
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import local_platform as local
import stat
import uuid
import time
from relay_core import RelayError, require, valid_for

PROTOCOL = 1
NOTICE = ("An enabled pair may wake an archived conversation and consume quota. "
          "启用后归档仍可能唤醒并消耗额度。请核准两端完整 ID 及双向通信权限。")


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS message_modes(
        mid TEXT PRIMARY KEY, mode TEXT NOT NULL CHECK(mode IN ('standard','advanced')))''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS delete_message_mode AFTER DELETE ON messages
                  BEGIN DELETE FROM message_modes WHERE mid=OLD.mid; END''')
    # Additive migration. Deliberately never derive grants from aliases or history.
    db.execute("""CREATE TABLE IF NOT EXISTS links(
        a TEXT NOT NULL,b TEXT NOT NULL, state TEXT NOT NULL,
        generation TEXT NOT NULL, revision TEXT NOT NULL, PRIMARY KEY(a,b),
        CHECK(a<b AND state IN ('enabled','paused','revoked')))""")
    db.execute("""CREATE TABLE IF NOT EXISTS link_messages(
        mid TEXT PRIMARY KEY,generation TEXT NOT NULL,revision TEXT NOT NULL,
        alias TEXT, claimed INTEGER NOT NULL DEFAULT 0 CHECK(claimed IN (0,1)))""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS delete_link_message AFTER DELETE ON messages
                  BEGIN DELETE FROM link_messages WHERE mid=OLD.mid; END""")


def existing(directory):
    """Receiver-side check. Never create a missing routing store."""
    directory = Path(directory)
    path = directory/'routes.sqlite3'
    for p, kind in ((directory,stat.S_ISDIR),(path,stat.S_ISREG)):
        require(local.owned(p,kind),
                'unsafe Link store')
    db = sqlite3.connect(path.as_uri()+'?mode=rw', uri=True, timeout=3)
    db.execute('PRAGMA trusted_schema=OFF')
    return db


def pair(sender, target):
    a,b=sorted((sender,target))
    for address in (a,b):
        h,_,uid=address.partition(':')
        require(valid_for(h,uid), 'expected full HOST:ID')
    require(a.partition(':')[0]!=b.partition(':')[0], 'bad routing: cross-host only')
    return a,b


def local_address(db, address):
    root = relations.directory(db)
    if root:
        return relations.resolve(relations.load(root), address)
    host,_,key=address.partition(':')
    if key.startswith('@'):
        row=db.execute('SELECT uid FROM aliases WHERE host=? AND key=?',(host,key[1:])).fetchone()
        require(row is not None,'unregistered alias')
        key=row[0]
    require(valid_for(host,key),'Link management accepts HOST:ID or HOST:@alias only')
    return host+':'+key


def status(db):
    root = relations.directory(db) if db is not None else None
    if root:
        return [dict(pair=k.split(),state=row[0]) for k,row in sorted(relations.load(root)["links"].items())
                if row[0] != "revoked"]
    if db is None or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='links'").fetchone():
        return []
    return [dict(pair=[a,b],state=s) for a,b,s in db.execute(
        "SELECT a,b,state FROM links WHERE state!='revoked' ORDER BY a,b")]


def transition(db, action, addresses, confirmation=None):
    """Local management only. The confirmation pins the preview, not user identity."""
    require(action in ('enable','pause','revoke') and len(addresses)==2,'expected a pair')
    require(action=='enable' or confirmation is None,'confirmation applies only to enable')
    root = relations.directory(db)
    if root:
        return relations.change(root, action, addresses, confirmation, pair, NOTICE)
    with db:
        db.execute('BEGIN IMMEDIATE')
        a,b=pair(*(local_address(db,x) for x in addresses))
        state,gen,rev=db.execute(
            'SELECT state,generation,revision FROM links WHERE a=? AND b=?',(a,b)
        ).fetchone() or ('off','','')
        result=dict(pair=[a,b],state=state,changed=False)
        if action=='enable':
            if state=='enabled':
                require(confirmation is None,'pair is already active; check current Link')
                return result
            path=db.execute('PRAGMA database_list').fetchone()[2]
            token=hashlib.sha256(json.dumps([path,a,b,state,rev]).encode()).hexdigest()[:24]
            if confirmation is None:
                return dict(result,warning=NOTICE,confirm=token)
            require(confirmation==token,'Link changed: review both full addresses again')
            if state!='paused':
                gen=uuid.uuid4().hex
            state='enabled'
        else:
            if state=='revoked' and action=='pause':
                # Remain revoked, but invalidate even a pending re-enable preview.
                action='revoke'
            if state=='off':
                # A stop while a first confirmation is outstanding must invalidate it.
                gen=uuid.uuid4().hex
                action='revoke'
            state='paused' if action=='pause' else 'revoked'
            # Repeated stops also invalidate an outstanding preview.
            if state==result['state']:
                db.execute("UPDATE links SET revision=? WHERE a=? AND b=?",(uuid.uuid4().hex,a,b))
                return result
        db.execute('INSERT OR REPLACE INTO links VALUES(?,?,?,?,?)',
                   (a,b,state,gen,uuid.uuid4().hex))
        return dict(result,state=state,changed=True)


def ticket(db, sender, target, parent=None, alias=None, amends=None):
    ends=pair(sender,target)
    root = relations.directory(db)
    if root:
        data = relations.load(root)
        row = data['links'].get(' '.join(ends))
        mismatch = alias and relations.resolve(data, alias)!=target
    else:
        row=db.execute('SELECT state,generation,revision FROM links WHERE a=? AND b=?',ends).fetchone()
        mismatch = alias and local_address(db,alias)!=target
    if mismatch:
        raise RelayError('alias changed; check the original target',code='LINK_CHANGED')
    if not row or row[0]!='enabled' or not row[1] or not row[2]:
        raise RelayError('Link paused' if row and row[0]=='paused' else 'no enabled Link',
                         code='LINK_PAUSED' if row and row[0]=='paused' else 'LINK_REQUIRED')
    for mid,src,dst in ((parent,target,sender),(amends,sender,target)):
        if mid is not None:
            match=db.execute('''SELECT 1 FROM link_messages AS l JOIN messages AS m ON m.mid=l.mid
                WHERE l.mid=? AND l.generation=? AND m.src=? AND m.dst=? AND l.claimed=1''',
                             (mid,row[1],src,dst)).fetchone()
            if not match:
                raise RelayError('old or unrelated message; no reply permission',code='LINK_CHANGED')
    return tuple(row[1:])


def original_mode(db, mid):
    # Retained pre-mode messages used the full feature set. Link/scope checks still apply.
    row=db.execute('SELECT mode FROM message_modes WHERE mid=?',(mid,)).fetchone()
    return row[0] if row else 'advanced'


def bind(db, mid, sender, target, parent, alias, expected, amends=None, *, mode=None):
    """Called in the same transaction that reserves the original message ID."""
    if ticket(db,sender,target,parent,alias,amends)!=expected:
        raise RelayError('Link changed during preparation',code='LINK_CHANGED')
    root = relations.directory(db)
    if root:
        modes.load(root)
    fixed = original_mode(db,parent) if parent else (modes.effective(root,sender) if root else 'advanced')
    require(fixed in ('advanced','standard') and mode in (None,fixed), 'mode changed before reservation')
    db.execute('INSERT INTO message_modes VALUES(?,?)',(mid,fixed))
    db.execute('INSERT INTO link_messages(mid,generation,revision,alias) VALUES(?,?,?,?)',
               (mid,*expected,alias))


def claim(db, mid, sender, target, parent, *, check_only=False, expected=None, deadline=None):
    """Serialize the last handoff with local changes. Never hold a write lock for host I/O."""
    root = relations.directory(db)
    with (modes.locked(root) if root else nullcontext()), db:
        db.execute('BEGIN IMMEDIATE')
        if root:
            modes.load(root)
            fixed=db.execute('SELECT mode FROM message_modes WHERE mid=?',(mid,)).fetchone()
            require(fixed and fixed[0] in ('standard','advanced'), 'missing durable mode')
            if parent:
                require(fixed[0]==original_mode(db,parent),'wrong reply mode')
            else:
                require(fixed[0]==modes.effective(root,sender), 'sender mode changed before dispatch')
        row=db.execute('''SELECT l.generation,l.revision,l.alias,l.claimed
            FROM link_messages AS l JOIN messages AS m ON m.mid=l.mid
            WHERE m.mid=? AND m.src=? AND m.dst=? AND m.parent IS ? AND m.state='pending' ''',
            (mid,sender,target,parent)).fetchone()
        if (not row or row[3] or (expected is not None and row[:2]!=expected) or
                (deadline is not None and time.monotonic() >= deadline) or
                ticket(db,sender,target,parent,row[2])!=row[:2]):
            raise RelayError('stale or already dispatched Link attempt',code='LINK_CHANGED')
        if not check_only:
            db.execute('UPDATE link_messages SET claimed=1 WHERE mid=?',(mid,))
