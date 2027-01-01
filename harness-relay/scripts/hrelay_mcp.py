#!/usr/bin/env -S python3 -I
"""hrelay · local MCP stdio, no listeners or automatic replies."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import threading
import uuid

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hrelay
import handoff
import provision
from mcp_context import Authority, address, digest
from relay_core import VERSION, HOSTS, MID, RelayError, require, wire

VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
MAX_LINE = 131072
HOST = dict(type='string', enum=list(HOSTS))
TARGET = dict(type='string', maxLength=262, description='Explicit HOST:ID, HOST:@alias or HOST:title')
ID = dict(type='string', pattern='^[0-9a-f]{24}$')
BODY = dict(text=dict(type='string', maxLength=16384, description='Authorized plain text, up to 16 KiB'),
            id=ID, dry_run=dict(type='boolean', default=False))


def tool(name, description, fields=None, required=()):
    return dict(name=name, description=description,
                inputSchema=dict(type='object', properties=fields or {}, required=list(required),
                                 additionalProperties=False))


TOOLS = {item['name']: item for item in [
    tool('status', 'Show minimal relay readiness without contacting peers.'),
    tool('whoami', 'Identify this request only, or report unavailable identity.'),
    tool('find', 'Find authorized peer names. Never selects among multiple matches.',
         dict(host=HOST, query=dict(type='string', maxLength=256)), ['host']),
    tool('resolve', 'Resolve one authorized, unambiguous cross-host address.',
         dict(target=TARGET), ['target']),
    tool('send', 'Send one authorized agent message. Use a stable id. No wake or automatic retry.',
         dict(target=TARGET, handoff=handoff.SEND, **BODY), ['target']),
    tool('reply', 'Reply only to the original sender with explicit user permission.',
         dict(reply_to=ID, handoff=handoff.REPLY, **BODY), ['reply_to']),
    tool('receipt', 'Read existing scoped transport metadata without changing the store.',
         dict(id=ID), ['id']),
    tool('create_session', 'Approved empty Codex or DSH session only. Preview by default.',
         dict(host=dict(type='string',enum=['codex','dsh']), workspace=dict(type='string',maxLength=96),
              title=dict(type='string',maxLength=128), request_id=dict(type='string',maxLength=96),
              dry_run=dict(type='boolean',default=True)),
         ['host','workspace','title','request_id']),
]}


def validate(name, args):
    spec = TOOLS[name]['inputSchema']
    fields = spec['properties']
    require(isinstance(args, dict) and set(spec['required']) <= args.keys() <= fields.keys(),
            'invalid arguments')
    for key, value in args.items():
        field = fields[key]
        if key=='handoff':
            handoff.validate(value,field)
        elif field['type'] == 'boolean':
            require(type(value) is bool, 'boolean required')
        else:
            require(isinstance(value, str) and len(value) <= field.get('maxLength', 24),
                    'invalid field')
            value.encode('utf-8')
            if field is ID:
                require(MID.fullmatch(value), 'invalid id')
            if 'enum' in field:
                require(value in field['enum'], 'invalid host')


def database():
    return hrelay.connect()


def scoped_message(db, ctx, mid, since=0):
    row = hrelay.message(db, mid, since)
    require(ctx.sender in (row['sender'], row['target']), 'unavailable')
    peer = row['target'] if ctx.sender == row['sender'] else row['sender']
    scope = ctx.scope(peer)
    require(db.execute('SELECT 1 FROM message_scopes WHERE mid=? AND scope=?',
                       (mid, scope)).fetchone(), 'unavailable')
    return row, scope


def lookup(db, ctx, host, query):
    if not any(x.startswith(host + ':') for x in ctx.peers):
        return []
    if host in ('dsh','ag'):
        import relations
        root = relations.directory(db)
        rows = ([(uid,alias.split(':@')[1]) for alias,uid in relations.load(root)['aliases'].items()
                 if alias.startswith(host+':@')] if root else
                db.execute('SELECT uid,key FROM aliases WHERE host=?', (host,)))
        return [dict(address=host+':'+uid, alias=host+':@'+alias) for uid, alias in rows
                if host+':'+uid in ctx.peers and (query.casefold() in alias.casefold() or query == uid)]
    return [dict(address=host+':'+uid, title=title) for uid, title in hrelay.rows(host, query).items()
            if host+':'+uid in ctx.peers]


def native_directory(ctx, entries, name, args):
    """Filter even host-supplied metadata against this one call's allowed peers."""
    dest = args.get('target', '')
    host, key = hrelay.parse_addr(dest) if name=='resolve' else (args['host'], '')
    query = args.get('query','').casefold()
    rows = []
    for item in entries:
        peer = item['address']
        if peer not in ctx.peers or address(peer)[0]!=host:
            continue
        if item.get('instance')!=ctx.peers[peer] or item.get('workspace')!=ctx.workspace:
            continue
        title = item.get('title','')
        require(isinstance(title,str) and len(title)<=256,'invalid title')
        state = item.get('state','unknown')
        if state not in ('idle','busy','unloaded','unreachable'):
            state = 'unknown'
        if name=='resolve' and dest!=peer and key!=title:
            continue
        if name=='find' and query not in title.casefold() and query not in peer:
            continue
        rows.append(dict(address=peer,title=title,state=state))
    if name=='find':
        return rows
    require(len(rows)==1,'ambiguous or missing target')
    return rows[0]


def result(data, error=False):
    return dict(isError=error, content=[dict(type='text', text=json.dumps(data, ensure_ascii=False))])


def call(authority, rid, name, args, meta):
    try:
        validate(name, args)
        req = (rid, name, digest([rid, name, args]))
    except (RelayError, ValueError, TypeError):
        return result({'error': 'invalid arguments'}, True)
    ctx = None
    if authority and isinstance(meta, dict) and not {'sender','caller','workspace','instance'} & meta.keys():
        try:
            ctx = authority.check(req)
        except (RelayError, OSError, ValueError, TypeError, RuntimeError):
            pass
    if name == 'status':
        return result(dict(transport='stdio', verified=bool(ctx)))
    if name == 'whoami':
        if ctx:
            return result(dict(address=ctx.sender, workspace=ctx.workspace, instance=ctx.instance))
        return result(dict(verified=False, reason='no trusted per-call identity'))
    if not ctx:
        return result({'error': 'unverified caller'}, True)

    def gate():
        hrelay.modes.advanced(hrelay.STATE,ctx.sender)

    def authorize(target):
        gate()
        again = authority.check(req, 'deliver', target)
        require(again == ctx, 'binding changed')
        return again.scope(target)

    def disclose(value):
        require(authority.check(req, 'return') == ctx, 'binding changed')
        return result(value)

    mid = None
    try:
        gate()
        native = getattr(authority, 'native', False)
        def forward(target, mid, parent, metadata=None):
            extra={'handoff':metadata} if metadata is not None else {}
            gate()
            return authority.invoke(req, target=target, mid=mid, parent=parent, **extra)

        if name == 'receipt':
            with closing(hrelay.reader()) as db:
                since = hrelay.cutoff()
                row, scope = scoped_message(db, ctx, args['id'], since)
                value = hrelay.receipt(db, args['id'], row, scope, viewer=ctx.sender, since=since)
            return disclose(value)
        with closing(database()) as db:
            if name == 'create_session':
                receipt = provision.create(db, authority, req, ctx, args)
                return result(receipt, receipt['state'] in ('failed','conflict','unknown'))
            if native and name in ('find','resolve'):
                require(authority.check(req, 'return') == ctx,'binding changed')
                rows=authority.invoke(req).get('rows')
                require(isinstance(rows,list),'invalid directory')
                return result(native_directory(ctx, rows, name, args))
            if name == 'find':
                return disclose(lookup(db, ctx, args['host'], args.get('query', '')))
            parent = args.get('reply_to')
            if name == 'reply':
                row, _ = scoped_message(db, ctx, parent)
                require(row['target'] == ctx.sender, 'not the recipient')
                dst = address(row['sender'])
            elif native and name == 'send':
                dst = address(args['target'])
                require(args['target'] in ctx.peers, 'unavailable')
            else:
                dst = hrelay.resolve(db, args['target'], allowed=ctx.peers)
            if name == 'resolve':
                return disclose(dict(address=':'.join(dst)))
            mid = args.get('id', uuid.uuid4().hex[:24])
            dry = args.get('dry_run', False)
            sent = hrelay.send(db, address(ctx.sender), dst, args.get('text',''), mid, parent, dry,
                               authorize, forward if native else None,
                               handoff_data=args.get('handoff'), binding=ctx.scope(':'.join(dst)),
                               alias=hrelay.alias_used(args.get('target'),dst))
            return disclose(sent) if dry else result(sent)
    except (OSError, sqlite3.Error, ValueError, RelayError, TypeError, RuntimeError) as exc:
        if isinstance(exc, RelayError) and exc.code in ('LINK_REQUIRED','LINK_PAUSED','LINK_CHANGED'):
            return result(dict(error='Link unavailable; review the original pair',code=exc.code), True)
        # Provider responses, ambiguous IDs and private paths must not reach other callers.
        if mid:
            return result(dict(error='not confirmed; check original id, do not retry', id=mid), True)
        return result({'error': 'unavailable or outside allowed scope'}, True)


def error(rid, code, message):
    return dict(jsonrpc='2.0', id=rid, error=dict(code=code, message=message))


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate key')
    return obj


def serve(authority=None):
    state = 'new'
    pending = set()
    lock = threading.Condition()

    def emit(obj):
        sys.stdout.buffer.write(wire(obj))
        sys.stdout.buffer.flush()

    def run(rid, name, args, meta):
        try:
            response = dict(jsonrpc='2.0', id=rid, result=call(authority, rid, name, args, meta))
            wire(response)
        except Exception:
            response = error(rid, -32603, 'internal error')
        with lock:
            pending.remove(rid)
            lock.notify()
            emit(response)

    def handle(msg):
        nonlocal state
        if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0' or not isinstance(msg.get('method'), str):
            return error(None, -32600, 'invalid request')
        rid, method, params = msg.get('id'), msg['method'], msg.get('params', {})
        if 'id' not in msg:
            if method == 'notifications/initialized' and state == 'initializing':
                state = 'ready'
            return
        if type(rid) not in (int, str) or rid in pending:
            return error(None, -32600, 'invalid or duplicate id')
        if not isinstance(params, dict):
            return error(rid, -32602, 'invalid params')
        if method == 'initialize' and state == 'new':
            version = params.get('protocolVersion')
            if not (isinstance(version, str) and isinstance(params.get('capabilities'), dict)
                    and isinstance(params.get('clientInfo'), dict)):
                return error(rid, -32602, 'invalid initialization')
            data = dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                        capabilities={'tools': {}}, serverInfo=dict(name='hrelay', version=VERSION))
            state = 'initializing'
        elif method == 'ping':
            data = {}
        elif state != 'ready':
            return error(rid, -32600, 'initialize first')
        elif method == 'tools/list':
            data = dict(tools=list(TOOLS.values()))
        elif method == 'tools/call':
            name = params.get('name')
            if not isinstance(name, str) or name not in TOOLS or set(params)-{'name','arguments','_meta'}:
                return error(rid, -32602, 'invalid tool request')
            # Absorb a short burst without buffering unbounded requests.
            if not lock.wait_for(lambda: len(pending) < 16, timeout=3):
                return error(rid, -32000, 'busy')
            pending.add(rid)
            workers.submit(run, rid, name, params.get('arguments', {}), params.get('_meta', {}))
            return
        else:
            return error(rid, -32601, 'method not found')
        return dict(jsonrpc='2.0', id=rid, result=data)

    stream = sys.stdin.buffer
    with ThreadPoolExecutor(max_workers=4) as workers:
        while line := stream.readline(MAX_LINE+1):
            with lock:
                if len(line) > MAX_LINE:
                    while line and not line.endswith(b'\n'):
                        line = stream.readline(MAX_LINE+1)
                    emit(error(None, -32600, 'request too large'))
                    continue
                try:
                    msg = json.loads(line.decode('utf-8'), object_pairs_hook=unique)
                    wire(msg)
                    response = handle(msg)
                except (ValueError, RecursionError):
                    response = error(None, -32700, 'parse error')
                if response:
                    emit(response)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--context-fd', type=int)
    parser.add_argument('--workspace')
    parser.add_argument('--action-fd', type=int)
    opts = parser.parse_args()
    if (opts.context_fd is None) != (opts.workspace is None):
        parser.error('supply --context-fd and --workspace together')
    channel = None
    if opts.context_fd is not None:
        try:
            channel = Authority(opts.context_fd, opts.workspace, opts.action_fd)
        except (OSError, ValueError, OverflowError, RelayError):
            print('hrelay: context unavailable, diagnostics only', file=sys.stderr)
    serve(channel)
