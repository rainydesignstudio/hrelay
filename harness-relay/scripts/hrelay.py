#!/usr/bin/env -S python3 -I
"""hrelay: address existing local Codex, Antigravity and DSH sessions."""
import argparse, json, subprocess, sys, sqlite3, time, uuid, os, re, shutil, stat
from pathlib import Path
from contextlib import closing, nullcontext
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from relay_core import (VERSION,HOME,STATE,private,rpc,valid,MID,require,RelayError,envelope,run_cli,HOSTS,valid_for,save_outcome)
import dsh_inbox
import dsh_wake
import handoff
import links
import modes
import relations

import local_platform as local

def cx_path():
    exe=local.locate_codex()
    require(exe,'codex CLI not found')
    return exe

def current():
    candidates=[(k,os.environ.get(v,'')) for k,v in [('ag','ANTIGRAVITY_CONVERSATION_ID'),('codex','CODEX_THREAD_ID')]]
    candidates.append(('dsh',os.environ.get('DSH_SESSION_ID')))
    found=[p for p in candidates if p[1]]
    require(all(valid_for(*p) for p in found),'malformed harness identity')
    require(len(found)==1,'run inside exactly one harness terminal with a conversation ID')
    return found[0]

def codex_names():
    data={}
    idx=Path(os.getenv('CODEX_HOME') or HOME/'.codex')/'session_index.jsonl'
    if not idx.is_file():return data
    with idx.open(encoding='utf8') as f:
        for line in f:
            try:r=json.loads(line)
            except ValueError:continue
            if isinstance(r,dict) and valid(r.get('id')):
                data[r['id']]=str(r.get('thread_name') or '')[:256]
    return data

def cutoff():
    return int(time.time()) - 30 * 86400


def reader(root=None):
    """No bootstrap or retention writes. All lookups share one SQLite snapshot."""
    try:
        if root is None:
            root = STATE
            require(local.owned(root,stat.S_ISDIR), 'unsafe relay data directory; require private directory (0700)')
        else:
            root = dsh_wake.directory(root)
        path = root / 'routes.sqlite3'
        require(local.owned(path,stat.S_ISREG,private=False), 'bad state path')
        # This store uses rollback journals. Even a mode=ro WAL reader may create -shm.
        with path.open('rb') as f:
            header = f.read(20)
        if header[:16] != b'SQLite format 3\0' or header[18:20] != b'\1\1':
            raise RelayError('unsupported or damaged route database', code='STORE_INVALID')
        db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=3)
    except FileNotFoundError as exc:
        raise RelayError('route database not found', code='STORE_MISSING') from exc
    try:
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        return db
    except Exception:
        db.close()
        raise


def connect(root=None):
    if root is None:
        private()
        root=STATE
    else:
        os.umask(0o077)
        root=dsh_wake.directory(root)
    p=root/'routes.sqlite3'
    if os.path.lexists(p):
        require(local.owned(p,stat.S_ISREG),'bad state path')
    db=sqlite3.connect(p,timeout=3)
    db.execute("PRAGMA trusted_schema=OFF")
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS aliases(host TEXT, key TEXT, uid TEXT, PRIMARY KEY(host,key))')
        db.execute('CREATE TABLE IF NOT EXISTS messages(mid TEXT PRIMARY KEY,src TEXT,dst TEXT,parent TEXT,state TEXT,ts INTEGER)')
        db.execute('CREATE TABLE IF NOT EXISTS message_scopes(mid TEXT PRIMARY KEY,scope TEXT NOT NULL)')
        db.execute('''CREATE TRIGGER IF NOT EXISTS delete_message_scope AFTER DELETE ON messages
                      BEGIN DELETE FROM message_scopes WHERE mid=OLD.mid; END''')
        handoff.install(db)
        links.install(db)
        db.execute("DELETE FROM messages WHERE ts < ?",(cutoff(),))
    return db

def parse_addr(value):
    host,_,tag=value.partition(':')
    require(host in HOSTS and 0<len(tag)<=256 and not any(ord(c)<32 for c in tag),
            'address must be HOST:NAME, HOST:@alias or HOST:ID (DSH requires @alias or session-UUID)')
    return host,tag

def identity(host,uid):
    require(valid_for(host,uid),'invalid session ID')
    if host=='dsh':return uid
    if host=='ag':return uid  # exact route; no host-wide conversation lookup
    return codex_names().get(uid,'')

def rows(host,q):
    require(host!='ag','AG title discovery unavailable; use registered aliases or full IDs')
    return {i:t for i,t in codex_names().items() if q.casefold() in t.casefold() or q==i}

def resolve(db,address,allowed=None):
    if ':' not in address:
        require(allowed is None,'explicit host required')
        host=current()[0]
        require(host!='dsh','choose codex: or ag: explicitly in DSH')
        address=('ag:' if host=='codex' else 'codex:')+address
    host,key=parse_addr(address)
    if allowed is not None:
        require(any(addr.startswith(host+':') for addr in allowed),'target unavailable')
    if key.startswith('@'):
        root=relations.directory(db)
        if root:
            r=(relations.resolve(relations.load(root),host+':'+key).split(':')[1],)
        else:
            r=db.execute('SELECT uid FROM aliases WHERE host=? AND key=?',(host,key[1:])).fetchone()
        require(r,'unregistered alias')
        key=r[0]
    if valid_for(host,key):
        require(allowed is None or host+':'+key in allowed,'target unavailable')
        identity(host,key)
        return host,key
    require(host!='dsh','use dsh:@alias or dsh:session-UUID')
    require(host!='ag','use ag:@alias or ag:UUID')
    hits=[uid for uid,title in rows(host,key).items() if title==key]
    require(hits,'no exact name match; find a title, register an alias or specify a UUID')
    require(len(hits)==1,'ambiguous name; specify UUID: '+', '.join(hits))
    require(valid(hits[0]),'malformed session id')
    require(allowed is None or host+':'+hits[0] in allowed,'target unavailable')
    return host,hits[0]

def alias_used(raw,dst):
    if raw and raw.split(':',1)[-1].startswith('@'):
        return dst[0]+':'+raw.split(':',1)[-1]
    return None


def send(db,src,dst,text,mid=None,parent=None,dry=False,authorize=None,transport=None,
         *,handoff_data=None,binding=None,alias=None,selected=None):
    if local.WINDOWS and 'dsh' in (src[0],dst[0]):
        require(transport is None and local.dsh_available() and {src[0],dst[0]}=={'ag','dsh'},
                'Windows DSH requires the local AG and DSH CLI profile')
    mid=mid or uuid.uuid4().hex[:24]
    sender=':'.join(src)
    target=':'.join(dst)
    if parent:
        own=db.execute("SELECT scope FROM message_scopes WHERE mid=?",(parent,)).fetchone()
        require((own[0] if own else None)==binding,'reply outside original scope')
    profile=relations.directory(db)
    fixed=links.original_mode(db,parent) if parent else (
        modes.effective(profile,sender) if profile else 'advanced')
    require(fixed in ('standard','advanced') and selected in (None,fixed), 'invalid durable mode')
    require(binding is None or fixed=='advanced', 'MCP requires Advanced')
    meta=handoff.prepare(db,sender,target,parent,handoff_data,binding)
    packet=envelope(src,dst,mid,text,parent,meta)
    result=dict(id=mid,sender=sender,target=target,reply_to=parent,mode=fixed)
    if meta is not None:result['handoff']=meta
    amends=(meta or {}).get('amends')
    gate=links.ticket(db,sender,target,parent,alias,amends)
    if dry:return dict(result,state='dry-run')
    if db.execute('SELECT 1 FROM messages WHERE mid=?',(mid,)).fetchone():
        if meta is not None:
            require((authorize(target) if authorize else None)==binding,'handoff scope changed')
        return handoff.replay(db,mid,sender,target,parent,binding,meta)
    if not transport and dst[0]=='ag':
        status=rpc(op='status')
        require(status.get('version')==VERSION and type(status.get('link')) is int and status['link']==links.PROTOCOL and status.get('instance') and
                status.get('agentapi') and src[0] in status.get('senders',[]),
                'restart a compatible AG Link receiver')
        if meta is not None:
            require(status.get('handoff')==1,'Antigravity sidecar lacks handoff support')
    with (dsh_inbox.connect_peer(src,dst) if dst[0]=='dsh' and not transport else nullcontext()) as conn:
        # The MCP host must still approve this resolved peer after any blocking lookup.
        scope=authorize(target) if authorize else None
        if meta is not None:require(scope==binding,'handoff scope changed')
        with db:
            try:db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',
                           (mid,sender,target,parent,'pending',int(time.time())))
            except sqlite3.IntegrityError:
                return handoff.replay(db,mid,sender,target,parent,scope,meta)
            if scope is not None:
                db.execute('INSERT INTO message_scopes(mid,scope) VALUES(?,?)',(mid,scope))
            handoff.save(db,mid,meta)
            links.bind(db,mid,sender,target,parent,alias,gate,amends,mode=fixed)
        state='unknown'
        try:
            if transport:
                links.claim(db,mid,sender,target,parent,check_only=True)
                ack=transport(target,mid,parent,meta) if meta is not None else transport(target,mid,parent)
                require(ack.get('id')==mid and ack.get('target')==target and
                        ack.get('state') in ('accepted','queued','delivered'),'unconfirmed host delivery')
                state=ack['state']
            elif dst[0]=='dsh':
                links.claim(db,mid,sender,target,parent,check_only=True)
                dsh_inbox.deliver(conn,mid,text,parent,meta)
                state='delivered'
            elif dst[0]=='ag':
                extra={'handoff':meta} if meta is not None else {}
                links.claim(db,mid,sender,target,parent,check_only=True)
                ack=rpc(op='link-send',version=VERSION,link=links.PROTOCOL,instance=status['instance'],uid=dst[1],src=src[1],origin=src[0],text=text,mid=mid,parent=parent,**extra)
                require(ack.get('id')==dst[1] and ack.get('state')=='accepted','unverified response')
                state='accepted'
            else:
                # Do not pass sidecar or agent runtime variables through to Codex.
                env=local.child_environment()
                exe=cx_path()
                links.claim(db,mid,sender,target,parent)
                run_cli([exe,'queue','--thread',dst[1],'--message',packet],env=env)
                state='queued'
        except (EOFError,OSError,ValueError,RelayError,sqlite3.Error,KeyboardInterrupt) as exc:
            raise RelayError(f'id={mid}, delivery uncertain; do not auto-retry',
                             code='DELIVERY_UNCERTAIN', mid=mid) from exc
        finally:
            save_outcome(db,mid,state)
        return dict(result,state=state)

def message(db,mid,since=0):
    require(MID.fullmatch(mid),'bad message id')
    row=db.execute('SELECT src,dst,parent,state,ts FROM messages WHERE mid=? AND ts>=?',
                   (mid,since)).fetchone()
    if not row:
        raise RelayError('message not found or older than 30 days', code='RECEIPT_NOT_FOUND')
    return dict(zip(('sender','target','reply_to','state','timestamp'),row))

def receipt(db,mid,record=None,scope=None,*,viewer=None,since=0,reply_id=None):
    rec=record if record is not None else message(db,mid,since)
    rec['id']=mid
    # Plain legacy ledgers predate the optional metadata tables.
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'message_modes' in tables:
        row=db.execute('SELECT mode FROM message_modes WHERE mid=?',(mid,)).fetchone()
        if row:rec['mode']=row[0]
    meta=handoff.fetch(db,mid) if 'handoffs' in tables else None
    if 'handoffs' in tables and 'message_scopes' not in tables:
        raise RelayError('incomplete route schema', code='STORE_INVALID')
    if reply_id is not None:
        require(MID.fullmatch(reply_id) and reply_id != mid, 'expected a distinct reply id')
        if 'message_scopes' in tables:
            require(not db.execute('SELECT 1 FROM message_scopes WHERE mid=?',(mid,)).fetchone(),
                    'unavailable message')
    if rec['state'] in ('pending','unknown'):
        rec['next']='check_original_record'
    if meta is not None:
        if viewer is None:
            viewer=':'.join(current())
        require(viewer in (rec['sender'],rec['target']),'unavailable handoff')
        handoff.describe(db,rec,scope,meta,since)
        if reply_id is not None:
            # A mismatched binding is reported as an issue, never as a visible reply.
            rec['receipts']=[r for r in rec.get('receipts',[]) if r['handoff']]
            visible={r['id'] for r in rec['receipts']}
            rec['replies']=[rid for rid in rec['replies'] if rid in visible]
    else:
        query="""SELECT m.mid,m.state FROM messages m WHERE m.parent=? AND m.src=? AND m.dst=?
                 AND m.ts>=?"""
        args=(mid,rec['target'],rec['sender'],since)
        if scope is not None:
            query+=' AND EXISTS (SELECT 1 FROM message_scopes s WHERE s.mid=m.mid AND s.scope=?)'
            args+=(scope,)
        elif reply_id and 'message_scopes' in tables:
            query+=' AND NOT EXISTS (SELECT 1 FROM message_scopes s WHERE s.mid=m.mid)'
        if reply_id and 'handoffs' in tables:
            query+=' AND NOT EXISTS (SELECT 1 FROM handoffs h WHERE h.mid=m.mid)'
        # Single-number replies keep their original visibility. New counts require
        # a participant and the exact same CLI / MCP domain as the parent.
        if viewer is None and scope is None:
            try:
                viewer=':'.join(current())
            except RelayError:
                pass
        visible=viewer in (rec['sender'],rec['target'])
        if visible and scope is None and 'message_scopes' in tables:
            visible=not db.execute('SELECT 1 FROM message_scopes WHERE mid=?',(mid,)).fetchone()
        states="m.state IN ('accepted','queued','delivered')"
        if visible:
            pending="m.state IN ('pending','unknown')"
            if scope is None and 'message_scopes' in tables:
                pending+=' AND NOT EXISTS (SELECT 1 FROM message_scopes s WHERE s.mid=m.mid)'
            if 'handoffs' in tables:
                pending+=' AND NOT EXISTS (SELECT 1 FROM handoffs h WHERE h.mid=m.mid)'
            states+=' OR ('+pending+')'
        counts=dict(pending=0,unknown=0)
        rec['replies']=[]
        for rid,state in db.execute(query+' AND ('+states+')',args):
            if state in counts:
                counts[state]+=1
            else:
                rec['replies'].append(rid)
        if any(counts.values()):
            rec['unconfirmed_replies']=counts
    if reply_id is not None:
        rec['reply_check']=check_reply(db,rec,reply_id,since,tables)
    return rec


def check_reply(db, original, rid, since, tables):
    """Check only the supplied relation in the caller's existing CLI domain."""
    mid = original['id']
    review = dict(id=rid, result='needs_review', next='check_original_record')
    row = db.execute('SELECT parent,src,dst,state FROM messages WHERE mid=? AND ts>=?',
                     (rid,since)).fetchone()
    if not row:
        return dict(id=rid, result='not_found', next='check_original_record')
    if row[:3] != (mid, original['target'], original['sender']):
        return review
    if 'message_scopes' in tables and db.execute(
            'SELECT 1 FROM message_scopes WHERE mid=?',(rid,)).fetchone():
        return review
    if 'handoff' in original:
        # describe() has already checked scope, task, round and references.
        if not any(item['id']==rid for item in original['receipts']):
            return review
    elif 'handoffs' in tables and db.execute('SELECT 1 FROM handoffs WHERE mid=?',(rid,)).fetchone():
        return review
    state = row[3]
    if state in ('pending','unknown'):
        return dict(id=rid, result=state, state=state, next='check_original_record')
    if rid not in original['replies'] or original.get('needs_review') or original.get('next'):
        return review
    return dict(id=rid, result='matched', state=state, next='use_existing_receipt')

def main():
    if sys.argv[1:2]==["peer"]:
        import pairing
        try:
            return pairing.cli(sys.argv[2:],current)
        except (EOFError, TimeoutError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            raise RelayError("peer operation incomplete; check local status and original ID") from exc
    ap=argparse.ArgumentParser(description='Local cross-harness relay. Messages are not user authorization.')
    ap.add_argument('--state-dir',help='isolated DSH wake profile, including its own Link and ledger')
    subs=ap.add_subparsers(dest='mode',required=True)
    ap.epilog='Optional separate two-device profile: hrelay peer --help'
    mode=subs.add_parser('mode',help='Show or change defaults for new requests only')
    mode.add_argument('action',choices=('show','list','set','clear','default'))
    mode.add_argument('choice',nargs='?',choices=modes.CHOICES)
    check=subs.add_parser('check-scope', help='compare an untrusted JSON description on stdin; no delivery')
    check.add_argument('--json', action='store_true', help='emit a machine-readable comparison')
    link=subs.add_parser('link',help='Manage a local pair. Archived targets may wake and use quota.')
    link.add_argument('action',choices=('enable','pause','revoke','status'))
    link.add_argument('pair',nargs='*',metavar='HOST:ID')
    link.add_argument('--confirm',help='confirm the exact pair from a reviewed enable preview')
    for op in ['status','whoami','aliases']:subs.add_parser(op)
    for op in ['register','unregister']:subs.add_parser(op).add_argument('alias')
    find=subs.add_parser('find',aliases=['list'],help='indexed titles or registered DSH aliases only')
    find.add_argument('host',choices=HOSTS)
    find.add_argument('query',nargs='?',default='')
    find.add_argument('--workspace',help='exact workspace for scoped DSH Desktop discovery')
    inbox=subs.add_parser('receive', help='DSH only: wait for one message from one named peer')
    inbox.add_argument('--from',dest='peer',required=True)
    inbox.add_argument('--timeout',default=90,type=int)
    subs.add_parser('resolve').add_argument('target')
    receipt_cmd=subs.add_parser('receipt')
    receipt_cmd.add_argument('id')
    receipt_cmd.add_argument('--reply-id',help='check this reply against the original in one read')
    for op in ['send','reply']:
        p=subs.add_parser(op)
        p.add_argument('target',help='[HOST:]NAME, [HOST:]@ALIAS or [HOST:]UUID for send (DSH requires explicit host); original message ID for reply')
        p.add_argument('text',nargs='?',default='',help='use - to read from stdin')
        p.add_argument('--handoff',type=handoff.parse,help='optional handoff metadata as JSON')
        p.add_argument('--dry-run',action='store_true')
        if op=='reply':
            p.add_argument('--reply-ref',help='required with the original Lite ID')
        if op=='send':
            p.add_argument('--wake-if-idle',action='store_true',help='request a scoped DSH Desktop wake')
            p.add_argument('--workspace',help='exact DSH workspace name')
        p.add_argument('--id',help='optional idempotency key: 24 lowercase hex digits')
    a=ap.parse_args()
    try:
        return execute(a)
    except RelayError as exc:
        if a.mode in ('send','reply') and exc.code=='RECEIVER_UNAVAILABLE' and a.id and MID.fullmatch(a.id):
            exc.mid=a.id
        raise


def execute(a):
    if a.mode=='mode':
        require(not a.state_dir,'mode applies to the installation, not a wake directory')
        return modes.command(a, STATE, current)
    if local.WINDOWS:
        require(not getattr(a,'state_dir',None) and not getattr(a,'wake_if_idle',False)
                and not (a.mode in ('find','list') and a.workspace is not None),
                'DSH wake unavailable on Windows')
        if a.mode=='receive':
            require(local.dsh_available() and a.peer.startswith('ag:'),
                    'Windows receive requires the selected AG and DSH hosts and --from ag:...')
    if a.mode=='check-scope':
        # Stay ahead of all state, identity, host and transport lookups.
        import scope_check
        report=scope_check.compare(scope_check.read_input(sys.stdin.buffer))
        print(json.dumps(report, ensure_ascii=False) if a.json else scope_check.render(report))
        # A successful comparison is never an execution grant, including in shell chains.
        raise SystemExit(3)
    if a.state_dir and relations.selected(dsh_wake.directory(a.state_dir)):
        root=Path(a.state_dir)
        if a.mode=='aliases':
            return {k:k.split(':')[0]+':'+v for k,v in sorted(relations.load(root)['aliases'].items())}
        require(a.mode=='receipt' or (a.mode=='link' and a.action=='status'),
                'keep the wake profile separate from an installation')
    controls=not a.state_dir and relations.selected(STATE)
    if a.mode=='link':
        if a.action=='enable' and not a.state_dir:
            modes.load(STATE)
        if a.action=='status':
            require(not a.pair and not a.confirm,'link status takes no operands')
            if controls:return links.status(STATE)
            try:
                with closing(reader(a.state_dir)) as db:
                    return links.status(db)
            except RelayError as e:
                if e.code=='STORE_MISSING':return []
                raise
        require(len(a.pair)==2,'specify exactly two complete addresses or registered aliases')
        with (nullcontext(STATE) if controls else closing(connect(a.state_dir))) as db:
            preview=links.transition(db,a.action,a.pair,a.confirm)
            if 'confirm' in preview and sys.stdin.isatty() and sys.stderr.isatty():
                print(preview['warning'], ' ↔ '.join(preview['pair']),file=sys.stderr)
                print('Enable this Link? [y/N]',file=sys.stderr,flush=True)
                if sys.stdin.readline().strip().lower() in ('yes','y'):
                    return links.transition(db,a.action,a.pair,preview['confirm'])
            return preview
    selected=None
    if a.mode=='receipt' and a.id.startswith('lite.'):
        raise RelayError('no durable Lite history',code='LITE_UNAVAILABLE')
    if a.mode in ('reply','send'):
        import lite
        if a.mode=='reply' and (a.target.startswith(lite.PREFIX) or a.reply_ref is not None):
            return lite.request(a,':'.join(current()))
        if a.mode=='send' and not a.wake_if_idle and not a.state_dir:
            src=current()
            selected=modes.effective(STATE,':'.join(src))
            if selected=='lite':
                dst=resolve(STATE,a.target)
                return lite.request(a,':'.join(src),':'.join(dst),alias_used(a.target,dst))
        if a.id and a.id.startswith(lite.PREFIX):
            lite.failure("Lite ID outside original request")
    wake=getattr(a,'wake_if_idle',False)
    discover=a.mode in ('find','list') and a.workspace is not None
    if wake or discover:
        modes.advanced(STATE,':'.join(current()))
        require(not wake or a.handoff is None,'legacy wake grant only covers text, use an authorized session adapter')
        root=dsh_wake.directory(a.state_dir)
        if discover:
            require(a.host=='dsh' and bool(a.query),'supply the exact DSH title or session ID')
            return [dsh_wake.inspect(root,current(),a.workspace,'dsh:'+a.query)]
        src=current()
        target=a.target
        if target.startswith('dsh:@'):
            p=root/'routes.sqlite3'
            require(p.is_file() and not p.is_symlink(),'unregistered alias')
            with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True) as aliases:
                target=':'.join(resolve(aliases,target))
        info=dsh_wake.inspect(root,src,a.workspace,target)
        body=sys.stdin.read(16385) if a.text=='-' else a.text
        return dsh_wake.submit(connect,root,info,body,a.id,a.dry_run,alias_used(a.target,('dsh',)))
    require(getattr(a,'workspace',None) is None,'--workspace requires --wake-if-idle')
    require(a.state_dir is None or a.mode in ('receipt','reply','register','unregister','aliases','resolve'),
            'unsupported operation for isolated state')
    if a.mode=='status':
        try:ag=rpc(op='status')
        except (RelayError,OSError,ValueError) as e:ag={'online':False,'reason':feedback(e)['error']}
        return dict(ag=ag,dsh={'transport':'receive-once' if local.dsh_available() else 'not-selected','in_session':valid_for('dsh',os.getenv('DSH_SESSION_ID'))},
                    codex=local.locate_codex(),
                    observation=dict(source='local_status', observed_at=int(time.time()),
                                     target='relay_endpoints', command_approval='unknown', turn_permissions='unknown'))
    if a.mode=='whoami':return dict(address=':'.join(current()))
    if a.mode=='register' and not a.state_dir:
        modes.load(STATE)
    if controls and a.mode in ('register','unregister'):
        return relations.register(STATE,current(),a.alias,a.mode=='unregister')
    if not a.state_dir and a.mode=='resolve':
        if controls or not a.target.split(':')[-1].startswith('@'):
            return dict(address=':'.join(resolve(STATE,a.target)))
        with closing(reader()) as db:
            return dict(address=':'.join(resolve(db,a.target)))
    if controls and a.mode=='aliases':
        return {k:k.split(':')[0]+':'+v for k,v in sorted(relations.load(STATE)['aliases'].items())}
    if a.mode in ('find','list'):
        require(len(a.query)<=256,'query too long')
        if a.host in ('dsh','ag'):
            if controls:
                return [dict(address=a.host+':'+uid,alias=key)
                        for key,uid in sorted(relations.load(STATE)['aliases'].items())
                        if key.startswith(a.host+':@') and
                        (a.query.casefold() in key.split(':@')[1].casefold() or a.query==uid)]
            try:
                with closing(reader()) as d:
                    return [{'address':a.host+':'+uid,'alias':a.host+':@'+key}
                        for key,uid in d.execute('SELECT key,uid FROM aliases WHERE host=?',(a.host,))
                        if valid_for(a.host,uid) and (a.query.casefold() in key.casefold() or a.query==uid)]
            except RelayError as e:
                if e.code=='STORE_MISSING':return []
                raise
        return [{'address':a.host+':'+i,'title':name} for i,name in rows(a.host,a.query).items()]
    if a.mode in ('receipt','aliases'):
        with closing(reader(a.state_dir)) as db:
            if a.mode=='receipt':
                return receipt(db,a.id,since=cutoff(),reply_id=a.reply_id)
            return {h+':@'+k:h+':'+u for h,k,u in db.execute('SELECT host,key,uid FROM aliases ORDER BY host,key')}
    if a.mode=='reply':
        require(MID.fullmatch(a.target),'expected original message ID')
        modes.load(STATE)
        with closing(reader(a.state_dir)) as history:
            message(history,a.target,cutoff())
    if a.mode=='receive':
        require(modes.effective(STATE,':'.join(current()))!='lite',
                'DSH one-shot requires Standard or Advanced')
    db=connect(a.state_dir)
    if a.mode=='resolve':return dict(address=':'.join(resolve(db,a.target)))
    src=current()
    if a.mode=='receive':
        require(src[0]=='dsh' and a.peer.startswith(('codex:','ag:')), 'run inside DSH with --from codex:... or ag:...')
        return dsh_inbox.wait_one(db,src,resolve(db,a.peer),a.timeout)
    if a.mode in ('register','unregister'):
        h,u=src
        require(re.fullmatch(r'[\w.-]{1,64}',a.alias),'invalid alias')
        with db:
            if a.mode=='register':
                db.execute('INSERT OR IGNORE INTO aliases VALUES(?,?,?)',(h,a.alias,u))
                require(resolve(db,h+':@'+a.alias)==src,'alias already owned by another session')
            else:
                require(db.execute('DELETE FROM aliases WHERE host=? AND key=? AND uid=?',(h,a.alias,u)).rowcount,
                        'alias is absent or belongs to another session')
        return {'action':a.mode,'alias':h+':@'+a.alias,'address':h+':'+u}
    parent=None
    if a.mode=='reply':
        parent=a.target
        original=message(db,parent)
        require(original['target']==':'.join(src),'only the addressed conversation may reply')
        if a.state_dir:
            dst=parse_addr(original['sender'])
            require(src[0]=='dsh' and dst[0]=='codex' and valid_for(*dst) and original['state']=='accepted',
                    'expected an accepted wake from Codex')
        else:dst=resolve(db,original['sender'])
    else:dst=resolve(db,a.target)
    alias=alias_used(a.target,dst) if not parent else None
    text=a.text
    if text=='-':
        # A slow pipe must not adopt a different permission after a pause or revoke.
        at_start=links.ticket(db,':'.join(src),':'.join(dst),parent,alias)
        text=sys.stdin.read(16385)
        if at_start!=links.ticket(db,':'.join(src),':'.join(dst),parent,alias):
            raise RelayError('Link changed while reading stdin',code='LINK_CHANGED')
    return send(db,src,dst,text,a.id,parent,a.dry_run,handoff_data=a.handoff,alias=alias,selected=selected)

NEXT = {
    'MODE_INVALID': 'review_mode_config',
    'LITE_UNAVAILABLE': 'check_original_no_fallback',
    'LITE_UNCERTAIN': 'do_not_resend',
    'LINK_REQUIRED': 'review_link',
    'LINK_PAUSED': 'review_link',
    'LINK_CHANGED': 'review_original_pair',
    'STORE_MISSING': 'check_installation',
    'ACCESS_DENIED': 'check_read_access',
    'STORE_INVALID': 'inspect_store',
    'STORE_UNAVAILABLE': 'check_store',
    'STORE_BUSY': 'check_store',
    'RECEIPT_NOT_FOUND': 'check_original_record',
    'RECEIVER_UNAVAILABLE': 'check_receiver',
    'DUPLICATE_ID': 'check_original_record',
    'DELIVERY_UNCERTAIN': 'check_original_record',
    'REQUEST_FAILED': 'review_request',
}


def feedback(exc):
    """Keep provider and filesystem details out of structured errors."""
    code = 'REQUEST_FAILED'
    if isinstance(exc, RelayError):
        code, reason = exc.code, str(exc)
    elif isinstance(exc, PermissionError):
        code, reason = 'ACCESS_DENIED', 'access denied'
    elif isinstance(exc, sqlite3.Error):
        kind = getattr(exc, 'sqlite_errorcode', 0) & 255
        if kind in (5, 6):  # SQLITE_BUSY / SQLITE_LOCKED
            code, reason = 'STORE_BUSY', 'route database busy'
        elif kind in (3, 8, 23):
            code, reason = 'ACCESS_DENIED', 'database access denied'
        elif kind in (10, 13, 14):
            code, reason = 'STORE_UNAVAILABLE', 'route database unavailable'
        else:
            code, reason = 'STORE_INVALID', 'invalid route database or schema'
    elif isinstance(exc, json.JSONDecodeError):
        code, reason = 'STORE_INVALID', 'invalid metadata'
    else:
        reason = 'operation failed'
    fields = dict(error=reason, code=code, next=NEXT.get(code,"review_request"))
    if getattr(exc, 'mid', None):
        fields['id'] = exc.mid
        if str(exc.mid).startswith('lite.'):
            fields['next']='do_not_resend'
    return fields


if __name__=='__main__':
    if local.WINDOWS:
        for stream in (sys.stdin,sys.stdout,sys.stderr):
            stream.reconfigure(encoding='utf-8')
    try:
        result=main()
        if result is not None:print(json.dumps(result,ensure_ascii=False))
    except (RelayError,ValueError,OSError,sqlite3.Error) as e:
        print(json.dumps(feedback(e),ensure_ascii=False),file=sys.stderr)
        sys.exit(1)
