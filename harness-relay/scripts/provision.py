"""Durable one-shot provisioning receipts. Host adapters own all real lifecycle operations."""
import sqlite3
from mcp_context import digest, label
from relay_core import RelayError, valid_for, require, check_text

STATES = ('queued', 'created', 'verified', 'unknown', 'failed', 'conflict', 'ready')


def create(db, authority, request, ctx, args):
    require(getattr(authority, 'native', False), 'missing host adapter')
    host, title, workspace = args['host'], args['title'], args['workspace']
    require(host!='ag','AG project creation unavailable')
    require(label(workspace) == ctx.workspace, 'wrong workspace')
    key = label(args['request_id'])
    require(title == title.strip() and title.isprintable(), 'invalid title')
    check_text(title)
    require('prompt' not in args, 'empty creation only; enable Link before messaging')
    dry = args.get('dry_run', True)
    owner = digest([ctx.instance, ctx.sender, workspace])
    slot = digest([workspace,host,title.casefold()])
    payload = digest({k:v for k,v in args.items() if k!='dry_run'})
    base = dict(host=host, title=title, workspace=workspace, request_id=key)
    def out(state, uid=None):
        value = dict(base,state=state)
        if uid:
            value['session_id']=uid
            if state=='verified':
                value['address']=host+':'+uid
        return value
    if not dry:
        with db:
            db.execute('''CREATE TABLE IF NOT EXISTS creations(
                key TEXT PRIMARY KEY, owner TEXT NOT NULL, slot TEXT UNIQUE NOT NULL,
                payload TEXT NOT NULL, state TEXT NOT NULL, uid TEXT)''')
            try:
                db.execute("INSERT INTO creations VALUES(?,?,?,?,'unknown',NULL)",
                           (key,owner,slot,payload))
            except sqlite3.IntegrityError:
                old = db.execute('SELECT state,uid FROM creations WHERE key=? AND owner=? AND payload=?',
                                 (key,owner,payload)).fetchone()
                require(authority.check(request,'create')==ctx,'revoked')
                require(old,'request conflict')
                return out(*old)
    try:
        require(authority.check(request,'return' if dry else 'create')==ctx,'revoked')
        import modes, relay_core
        modes.advanced(relay_core.STATE,ctx.sender)
        answer=authority.invoke(request)
        uid=answer.get('id')
        state=answer.get('state')
        require(state in STATES and (uid is None or valid_for(host,uid)), 'bad receipt')
        require(not dry or (state in ('ready','conflict','failed') and uid is None),'dry run wrote')
        require(dry or state!='ready','unconfirmed creation')
        if state in ('created','verified'):
            require(uid, 'missing id')
        if state=='verified' and not (answer.get('workspace')==workspace and answer.get('title')==title):
            state='created'
    except (ValueError, OSError, RuntimeError, RelayError):
        # Losing the host after reservation leaves a tombstone, never an implicit retry.
        return out('unknown')
    if not dry:
        with db:
            db.execute('UPDATE creations SET state=?,uid=? WHERE key=?',(state,uid,key))
    return out(state,uid)
