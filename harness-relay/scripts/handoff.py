"""Optional, domain-neutral references. Never read a file or execute a referenced action."""
import json
import re
from relay_core import RelayError, require

# Only short labels and locators; prose belongs to the transient message / business store.
LABEL = {'type':'string', 'maxLength':96, 'pattern':r'^[\w][\w.:-]*$'}
REF = {'type':'string','maxLength':384,'pattern':r'^[\w./:@+#~-]+$'}
ID = {'type':'string','maxLength':24,'pattern':'^[0-9a-f]{24}$'}
def fields(props, *required):
    return dict(type='object',additionalProperties=False,properties=props,required=list(required))

BINDING = dict(task=LABEL, round={'type':'integer','minimum':1,'maximum':2147483647},
               package=REF, business_workspace=REF, object=REF)
INFO = dict(result=LABEL, next=fields(dict(actor=LABEL,action=LABEL),'actor','action'),
            blocker=LABEL, evidence=REF, evidence_state={'type':'string','enum':['expired','unreadable']},
            base_revision=REF, result_revision=REF,
            resources=dict(type='array',minItems=1,maxItems=8,items=fields(
                dict(resource=REF,state=LABEL,observed_at={'type':'integer','minimum':1,'maximum':2**53-1},
                     evidence=REF),'resource','state','observed_at','evidence')))
SEND = fields({**BINDING,**INFO},'task','round')
REPLY = fields({**BINDING,**INFO,'kind':dict(type='string',enum=['reply','supplement','correction']),
                'amends':ID})


def validate(value, spec):
    typ=spec['type']
    if typ=='object':
        props=spec['properties']
        require(type(value) is dict and set(spec['required'])<=value.keys()<=props.keys(),
                'invalid handoff fields')
        for k,v in value.items():
            validate(v,props[k])
    elif typ=='array':
        require(type(value) is list and spec['minItems']<=len(value)<=spec['maxItems'],'invalid resources')
        for item in value:
            validate(item,spec['items'])
        require(len({x['resource'] for x in value})==len(value),'duplicate resource')
    elif typ=='integer':
        require(type(value) is int and spec['minimum']<=value<=spec['maximum'],'invalid handoff number')
    else:
        require(isinstance(value,str),'expected a metadata label')
        if 'enum' in spec:
            require(value in spec['enum'],'invalid handoff kind or evidence state')
        else:
            require(len(value)<=spec['maxLength'] and re.fullmatch(spec['pattern'],value)
                    and '://' not in value, 'invalid handoff label or reference')


def parse(raw):
    def unique(pairs):
        require(len(pairs)==len(dict(pairs)), 'duplicate handoff field')
        return dict(pairs)
    try:
        value=json.loads(raw,object_pairs_hook=unique)
    except (ValueError,RecursionError) as exc:
        raise RelayError('invalid handoff JSON') from exc
    require(isinstance(value,dict),'expected handoff object')
    return value


def install(db):
    db.execute('CREATE TABLE IF NOT EXISTS handoffs(mid TEXT PRIMARY KEY,meta TEXT NOT NULL)')
    db.execute('''CREATE TRIGGER IF NOT EXISTS delete_handoff AFTER DELETE ON messages
                  BEGIN DELETE FROM handoffs WHERE mid=OLD.mid; END''')


def fetch(db,mid):
    row=db.execute('SELECT meta FROM handoffs WHERE mid=?',(mid,)).fetchone()
    if not row:
        return None
    return stored_meta(row[0])


def stored_meta(raw):
    try:
        meta=parse(raw)
        validate(meta,REPLY if 'kind' in meta else SEND)
        if not {'task','round'} <= meta.keys():
            raise ValueError
        return meta
    except (ValueError, TypeError, RelayError, RecursionError) as exc:
        raise RelayError('invalid stored handoff',code='STORE_INVALID') from exc


def replay(db,mid,src,dst,parent,scope,meta):
    """Return a matching prior attempt without delivering anything, even if unknown."""
    if meta is None:
        raise RelayError('duplicate id; not sent; check receipt', code='DUPLICATE_ID', mid=mid)
    check_link(db,mid,src,dst,parent,scope)
    require(fetch(db,mid)==meta,'duplicate id; conflicting handoff')
    state,ts=db.execute('SELECT state,ts FROM messages WHERE mid=?',(mid,)).fetchone()
    return dict(id=mid,sender=src,target=dst,reply_to=parent,state=state,timestamp=ts,
                handoff=meta,duplicate=True)


def save(db,mid,meta):
    if meta is not None:
        db.execute('INSERT INTO handoffs VALUES(?,?)',(mid,json.dumps(meta,ensure_ascii=False)))


def prepare(db,sender,target,parent,value,scope):
    """Inherit identity only, never a previous delivery claim or a credential."""
    if value is not None:
        validate(value,REPLY if parent else SEND)
    if not parent:
        if value is None:return None
        data=dict(value)
    else:
        origin=fetch(db,parent)
        if origin is None:
            require(value is None,'original message has no handoff')
            return None
        check_link(db,parent,target,sender,None,scope)
        data={k:origin[k] for k in BINDING if k in origin}
        for k,v in (value or {}).items():
            require(k not in BINDING or data.get(k)==v,'conflicting inherited field')
            data[k]=v
        kind=data.setdefault('kind','reply')
        require(('amends' in data)==(kind!='reply'),'amendment requires type and reference')
        if kind!='reply':
            check_link(db,data['amends'],sender,target,parent,scope)
            previous=fetch(db,data['amends'])
            require(previous and all(previous.get(k)==origin.get(k) for k in BINDING),
                    'amendment outside original handoff')
    require(('base_revision' in data)==('result_revision' in data),'expected both versions')
    require(len(json.dumps(data,ensure_ascii=False).encode())<=8192,'handoff exceeds 8 KiB')
    return data


def check_link(db,mid,src,dst,parent,scope,since=0):
    # NULL is the CLI domain. Never allow it to join a bound MCP exchange.
    row=db.execute('''SELECT m.src,m.dst,m.parent,s.scope FROM messages m
                       LEFT JOIN message_scopes s ON s.mid=m.mid WHERE m.mid=? AND m.ts>=?''',(mid,since)).fetchone()
    require(row==(src,dst,parent,scope),'unavailable or mismatched handoff')


def review_issues(meta,state):
    """Flag incomplete reports on read. Never turn a delivery into a business decision."""
    issues=[]
    if state not in ('queued','accepted','delivered'):
        issues.append('transport_unconfirmed')
    if meta.get('evidence_state'):
        issues.append(meta['evidence_state'])
    if meta.get('kind') and meta.get('result')=='blocked' and not {'blocker','next'}<=meta.keys():
        issues.append('incomplete_blocker')
    return issues


def describe(db,rec,scope,meta,since=0):
    root=rec['id']
    check_link(db,root,rec['sender'],rec['target'],rec['reply_to'],scope,since)
    rec['handoff']=meta
    rec['replies']=[]
    issues=review_issues(meta,rec['state'])
    if rec['reply_to']:
        try:
            check_link(db,rec['reply_to'],rec['target'],rec['sender'],None,scope,since)
            original=fetch(db,rec['reply_to'])
            require(original and all(meta.get(k)==original.get(k) for k in BINDING),'binding mismatch')
        except RelayError:
            issues.append('original_unavailable')
        if meta.get('amends'):
            try:check_link(db,meta['amends'],rec['sender'],rec['target'],rec['reply_to'],scope,since)
            except RelayError:issues.append('reference_unavailable')
        if issues:rec['needs_review']=issues
        return rec
    rows=db.execute('''SELECT m.mid,m.state,m.ts,h.meta FROM messages m
          LEFT JOIN handoffs h ON h.mid=m.mid LEFT JOIN message_scopes s ON s.mid=m.mid
          WHERE m.parent=? AND m.src=? AND m.dst=? AND s.scope IS ? AND m.ts>=? ORDER BY m.ts,m.rowid''',
          (root,rec['target'],rec['sender'],scope,since)).fetchall()
    parsed=[(mid,state,ts,stored_meta(raw) if raw is not None else {}) for mid,state,ts,raw in rows]
    refs={mid for mid,_,_,item in parsed if 'kind' in item and
          all(item.get(k)==meta.get(k) for k in BINDING)}
    entries=[]
    corrections=set()
    for mid,state,ts,item in parsed:
        ref=item.get('amends')
        if mid not in refs:
            issues.append('binding_unavailable')
            item={}
        elif ref and ref not in refs:
            issues.append('reference_unavailable')
        if item.get('kind')=='correction':
            if ref in corrections:issues.append('competing_corrections')
            corrections.add(ref)
        flags=review_issues(item,state)
        issues.extend(flags)
        if mid in refs and 'transport_unconfirmed' not in flags:
            rec['replies'].append(mid)
        entries.append(dict(id=mid,reply_to=root,state=state,timestamp=ts,handoff=item))
    rec['receipts']=entries
    rec['association']='needs_review' if issues else 'linked' if rec['replies'] else 'unconfirmed'
    if issues:rec['needs_review']=sorted(set(issues))
    return rec
