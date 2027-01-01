"""Isolated pipe tests. No runtime secrets, installed providers or real accounts."""
from contextlib import closing
import json
from pathlib import Path
import select
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))
from mcp_context import Context, HostCall
SERVER = SCRIPTS / 'hrelay_mcp.py'
A, B, X = ['codex:' + str(uuid.uuid4()) for _ in range(3)]
C = 'ag:' + str(uuid.uuid4())
D = 'dsh:session-' + str(uuid.uuid4())
PEERS = {A: [C, D], B: [C], X: [C], C: [A, B, X], D: [A]}
INSTANCE = {v: v.split(':')[0]+'-local' for v in PEERS}


def permit(home,*pairs):
    """Explicitly enable only listed synthetic pairs in a disposable profile."""
    import links
    path=home/'.local/share/harness-relay'
    path.mkdir(parents=True,exist_ok=True,mode=0o700)
    import modes, relations
    if not (path/modes.CONFIG).exists():
        modes.replace(path/modes.CONFIG,dict(schema=1,default="advanced",sessions={}))
        relations.save(path,relations.empty())
    f=path/'routes.sqlite3'
    f.touch(mode=0o600,exist_ok=True)
    with closing(sqlite3.connect(f)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS messages(mid TEXT PRIMARY KEY,src TEXT,dst TEXT,parent TEXT,state TEXT,ts INTEGER)")
        links.install(db)
        for ends in pairs:
            plan=links.transition(db,'enable',ends)
            if 'confirm' in plan:
                links.transition(db,'enable',ends,plan['confirm'])


def new_id():
    return uuid.uuid4().hex[:24]


# Only transport is substituted. Real JSON-RPC, context channel, relay DB,
# address lookups, envelope construction and reply links run in the child.
CHILD = r"""
import runpy, sys, json, threading, pathlib
sys.path.insert(0, str(pathlib.Path(sys.argv[1]).parent))
import hrelay, ag_host
sys.argv = sys.argv[1:]
home = pathlib.Path.home()
barrier = threading.Barrier(2, timeout=5)

def transport(cmd, env=None):
    msg = json.loads(cmd[-1].splitlines()[1])
    if msg['text'].startswith('parallel-'):
        barrier.wait()
    if msg['text'] == 'uncertain':
        raise TimeoutError('sensitive provider error')
    with (home / msg['id']).open('x') as f:
        json.dump(msg, f)
    return b''

ag_host.AG = 'synthetic-agentapi'
hrelay.cx_path = lambda:'unused-codex'
hrelay.rpc = lambda **params: ag_host.handle(params)
ag_host.run_cli = hrelay.run_cli = transport
runpy.run_path(sys.argv[0], run_name='__main__')
"""


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False)+'\n').encode()


def trusted(sender, workspace='lab'):
    return Context(workspace, sender, INSTANCE[sender], {v: INSTANCE[v] for v in PEERS[sender]})


class Client:
    """A trusted multiplexer holds grants independently of the model's payload."""
    def __init__(self, home, trusted=True, workspace='lab'):
        self.home = home
        self.grants = {}
        self.mutate = lambda request, proof: proof
        self.serial = 0
        self.workspace = workspace
        self.db = home / '.local/share/harness-relay/routes.sqlite3'
        self.env = dict(HOME=str(home), PATH='/usr/bin:/bin', CODEX_THREAD_ID=X.split(':')[1])
        self.host, child = socket.socketpair()
        cmd = [sys.executable, '-IB', '-c', CHILD, str(SERVER)]
        if trusted:
            cmd += ['--context-fd', str(child.fileno()), '--workspace', workspace]
        self.proc = subprocess.Popen(cmd, pass_fds=(child.fileno(),) if trusted else (),
                                     env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, bufsize=0)
        child.close()
        self.thread = threading.Thread(target=self.prove, daemon=True)
        self.thread.start()

    def prove(self):
        with self.host.makefile('rb') as f:
            for line in f:
                q = json.loads(line)
                grant = self.grants.get(q['id'])
                out = {}
                if grant:
                    out = grant.answer(q, trusted(grant.ctx.sender, self.workspace))
                    if not grant.phase:
                        self.grants.pop(q['id'], None)
                self.host.sendall(encode(self.mutate(q, out)))

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=8)
        self.thread.join(timeout=2)
        self.host.close()
        self.proc.stdout.close()
        err = self.proc.stderr.read()
        self.proc.stderr.close()
        assert not self.proc.returncode and not err, (self.proc.returncode, err[:256])

    def read(self):
        ready, _, _ = select.select([self.proc.stdout], [], [], 8)
        assert ready, 'server hung'
        return json.loads(self.proc.stdout.readline())

    def rpc(self, method, **params):
        self.proc.stdin.write(encode(dict(jsonrpc='2.0', id='control', method=method, params=params)))
        return self.read()

    def init(self):
        obj = self.rpc('initialize', protocolVersion='2025-11-25', capabilities={},
                       clientInfo={'name':A,'version':'0'})
        assert obj['result']['serverInfo']['version'] == '0.2.8.1'
        self.proc.stdin.write(encode(dict(jsonrpc='2.0', method='notifications/initialized')))

    def issue(self, sender, name, args, meta=None):
        self.serial += 1
        rid = self.serial
        if sender:
            self.grants[rid] = HostCall(rid,name,args,trusted(sender,self.workspace),int(time.time())+20)
        params = dict(name=name, arguments=args, _meta=meta or {})
        self.proc.stdin.write(encode(dict(jsonrpc='2.0', id=rid, method='tools/call', params=params)))
        return rid

    def take(self, fail=False):
        obj = self.read()
        r = obj['result']
        data = json.loads(r['content'][0]['text'])
        assert r['isError'] == fail, data
        return obj['id'], data

    def call(self, actor, name, fail=False, meta=None, **args):
        rid = self.issue(actor, name, args, meta)
        response, data = self.take(fail)
        self.grants.pop(rid, None)
        assert response == rid
        return data


class Isolation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / 'ag').write_text(C.split(':')[1])
        self.index = self.home / '.codex/session_index.jsonl'
        self.index.parent.mkdir()
        self.index.write_bytes(b''.join(encode(dict(id=k.split(':')[1],thread_name=n))
                                       for k,n in [(A,'Editor'),(B,'Reviewer'),(X,'private title')]))

    def connect(self, *, paired=True, **kw):
        if paired:permit(self.home,(A,C),(B,C),(A,D))
        client = Client(self.home, **kw)
        self.addCleanup(client.close)
        client.init()
        return client

    def test_protocol_and_no_authority(self):
        cl = Client(self.home, False)
        self.addCleanup(cl.close)
        self.assertIn('error',cl.rpc('tools/list'))
        cl.proc.stdin.write(b'{bad\n')
        self.assertEqual(cl.read()['error']['code'],-32700)
        cl.init()
        specs = cl.rpc('tools/list')['result']['tools']
        self.assertEqual([s['name'] for s in specs],
                         ['status','whoami','find','resolve','send','reply','receipt','create_session'])
        self.assertEqual(cl.rpc('ping')['result'],{})
        self.assertIn('error', cl.rpc('tools/call', name='wake'))
        self.assertFalse(cl.call(None,'whoami',meta={'sender':A})['verified'])
        for name, args in [('find',dict(host='ag')),('resolve',dict(target=C)),('send',dict(target=C,text='x')),
                           ('receipt',dict(id=new_id())),('reply',dict(reply_to=new_id(),text='x'))]:
            cl.call(None,name,fail=True,meta={'sender':A},**args)
        self.assertFalse(cl.db.exists())

    def test_shared_concurrent_reverse_reply(self):
        cl = self.connect()
        self.assertEqual(cl.call(A,'whoami')['address'], A)
        self.assertEqual(cl.call(B,'whoami')['address'], B)
        requests = {cl.issue(s,'send',dict(target=C,text='parallel-测'+str(i))):s for i,s in enumerate([A,B])}
        delivered = {}
        for _ in range(2):
            rid, rec = cl.take()
            src = requests[rid]
            self.assertEqual((rec['sender'],rec['state']), (src,'accepted'))
            incoming = json.loads((self.home / rec['id']).read_bytes())
            self.assertEqual((incoming['sender'],incoming['recipient']), (src,C))
            delivered[src] = rec['id']
        for src in (B,A):
            parent = delivered[src]
            reply = cl.call(C,'reply',reply_to=parent,text='echo-'+parent)
            self.assertEqual(reply['state'],'queued')
            # Read the isolated Codex transport sink, not the acknowledgement.
            actual = json.loads((self.home / reply['id']).read_bytes())
            self.assertEqual((actual['sender'],actual['recipient'],actual['reply_to'],actual['text']),
                             (C,src,parent,'echo-'+parent))
            for actor in (src,C):
                self.assertEqual(cl.call(actor,'receipt',id=parent)['replies'],[actual['id']])
        self.assertEqual(len([f for f in self.home.iterdir() if len(f.name)==24]),4)
        self.assertNotIn(b'parallel-',cl.db.read_bytes())
        self.assertNotIn(b'echo-',cl.db.read_bytes())

    def test_revocation_and_forged_context(self):
        cl = self.connect()
        self.assertTrue(cl.call(A,'status')['verified'])
        cl.call(A,'send',target=C,text='x',sender=X,fail=True)
        cl.call(A,'send',target=C,text='x',meta={'sender':X},fail=True)
        cl.call(A,'send',target=C,text='x',dry_run=0,fail=True)
        for modify in [lambda q,p:dict(p,expires=0),
                       lambda q,p:dict(p,request=dict(q,workspace='another')),
                       lambda q,p:dict(p,request=dict(q,nonce='stale')),
                       lambda q,p:dict(p,sender='ag:bad')]:
            cl.mutate = modify
            cl.call(A,'send',target=C,text='x',fail=True)
        cl.mutate = lambda q,p: {} if q['target'] else p
        mid=new_id()
        cl.call(A,'send',id=mid,target=C,text='x',fail=True)
        self.assertFalse((self.home/mid).exists())
        cl.mutate = lambda q,p: {} if q['phase']=='return' else p
        cl.call(A,'find',host='ag',fail=True)
        cl.mutate = lambda q,p:p
        self.assertEqual(cl.call(B,'send',id=mid,target=C,text='ok')['sender'],B)
        self.assertFalse(cl.call(None,'whoami')['verified'])
        self.assertFalse(self.connect().call(None,'status')['verified'])

    def test_link_not_granted_by_context_or_alias(self):
        permit(self.home)
        cl=self.connect(paired=False)
        self.assertEqual(cl.call(A,'send',target=C,text='x',fail=True)['code'],'LINK_REQUIRED')
        permit(self.home,(A,C))
        parent=cl.call(A,'send',target=C,text='message')['id']
        import links
        with closing(sqlite3.connect(cl.db)) as db:
            links.transition(db,'pause',[C,A])
        cl.call(C,'reply',reply_to=parent,text='paused',fail=True)
        with closing(sqlite3.connect(cl.db)) as db:
            links.transition(db,'revoke',[A,C])
        permit(self.home,(A,C))
        cl.call(C,'reply',reply_to=parent,text='stale',fail=True)
        self.assertEqual(cl.call(A,'receipt',id=parent)['state'],'accepted')
        self.assertEqual(cl.call(C,'send',target=A,text='fresh')['state'],'queued')
        self.assertEqual(len([p for p in self.home.iterdir() if len(p.name)==24]),2)

    def test_host_binding_is_single_use(self):
        def binding():
            return HostCall(12, 'send', {'target':C,'text':'OK'}, trusted(A), int(time.time())+30)
        bind=dict(binding().expected, phase='bind', nonce='one', target=None)
        send=dict(bind, phase='deliver', nonce='two', target=C)
        claim=binding()
        self.assertTrue(claim.answer(bind,trusted(A)))
        self.assertFalse(claim.answer(send,None))
        self.assertFalse(claim.answer(send,trusted(A)))
        for wrong in (dict(bind,digest='wrong-body'),dict(bind,id=13),dict(bind,workspace='bad'),send):
            self.assertFalse(binding().answer(wrong,trusted(A)))
        self.assertFalse(binding().answer(bind,trusted(B)))
        claim=binding()
        self.assertTrue(claim.answer(bind,trusted(A)))
        self.assertTrue(claim.answer(send,trusted(A)))
        self.assertFalse(claim.answer(send,trusted(A)))

    def test_loss_of_trusted_channel(self):
        cl = self.connect(paired=False)
        self.assertTrue(cl.call(A,'status')['verified'])
        cl.host.shutdown(socket.SHUT_RDWR)
        self.assertFalse(cl.call(A,'status')['verified'])
        cl.call(A,'send',target=C,text='do not send',fail=True)
        self.assertFalse(cl.db.exists())

    def test_scope_alias_and_workspaces(self):
        cl = self.connect()
        cl.mutate = lambda q,p: dict(p,peers={A:INSTANCE[A], B:INSTANCE[B]}) if p.get('sender')==C else p
        self.assertEqual([r['address'] for r in cl.call(C,'find',host='codex')],[A,B])
        cl.call(C,'resolve',target=X,fail=True)
        self.assertEqual(cl.call(C,'resolve',target='codex:Editor')['address'],A)
        with self.index.open('ab') as f:
            f.write(encode(dict(id=B.split(':')[1],thread_name='Editor')))
        denied=cl.call(C,'resolve',target='codex:Editor',fail=True)
        self.assertNotIn(A,json.dumps(denied))
        import relations
        relations.register(cl.db.parent,A.split(':'),'peer')
        parent=cl.call(C,'send',target='codex:@peer',text='private')['id']
        relations.register(cl.db.parent,A.split(':'),'peer',True)
        relations.register(cl.db.parent,B.split(':'),'peer')
        self.assertEqual(cl.call(C,'resolve',target='codex:@peer')['address'],B)
        for other in (B,X):
            cl.call(other,'receipt',id=parent,fail=True)
            cl.call(other,'reply',reply_to=parent,text='no',fail=True)
        cl.call(C,'reply',reply_to=parent,text='no',fail=True)
        self.connect(workspace='other').call(A,'receipt',id=parent,fail=True)
        self.assertEqual(cl.call(A,'reply',reply_to=parent,text='OK')['target'],C)
        cl.mutate = lambda q,p: dict(p,instance='wrong-instance')
        cl.call(C,'receipt',id=parent,fail=True)

    def test_no_blind_retries(self):
        cl = self.connect()
        mid = new_id()
        denied=cl.call(A,'send',target=C,text='uncertain',id=mid,fail=True)
        self.assertNotIn('sensitive',json.dumps(denied))
        self.assertEqual(denied['id'],mid)
        self.assertEqual(cl.call(A,'receipt',id=mid)['state'],'unknown')
        cl.call(A,'send',target=C,text='again',id=mid,fail=True)
        self.assertFalse((self.home/mid).exists())
        mid = new_id()
        cl.issue(A,'send',dict(target=C,text='once',id=mid))
        cl.issue(A,'send',dict(target=C,text='once',id=mid))
        self.assertEqual(sorted(cl.read()['result']['isError'] for _ in range(2)),[False,True])
        self.assertEqual(cl.call(A,'receipt',id=mid)['state'],'accepted')

    def test_unconfirmed_counts_require_original_scope_and_fresh_identity(self):
        cl=self.connect()
        mid=cl.call(A,'send',target=C,text='test')['id']
        rid=new_id()
        cl.call(C,'reply',reply_to=mid,text='uncertain',id=rid,fail=True)
        with closing(sqlite3.connect(cl.db)) as db, db:
            for i in range(3):
                unrelated=new_id()
                db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',
                           (unrelated,C,A,mid,'pending',int(time.time()) if i!=2 else 0))
                if i:
                    scope=trusted(A,'other' if i==1 else 'lab').scope(C)
                    db.execute('INSERT INTO message_scopes VALUES(?,?)',(unrelated,scope))
        before=cl.db.read_bytes()
        for actor in (C,A):
            r=cl.call(actor,'receipt',id=mid)
            self.assertEqual(r['unconfirmed_replies'],dict(pending=0,unknown=1))
            self.assertNotIn(rid,json.dumps(r))
        cli=json.loads(subprocess.check_output(
            [sys.executable,'-IB',str(SCRIPTS/'hrelay.py'),'receipt',mid],
            env=dict(cl.env,CODEX_THREAD_ID=A.split(':')[1]),timeout=5))
        self.assertNotIn('unconfirmed_replies',cli)
        self.connect(workspace='other').call(A,'receipt',id=mid,fail=True)
        cl.call(B,'receipt',id=mid,fail=True)
        cl.mutate=lambda q,p:{} if q['phase']=='return' else p
        self.assertNotIn('unconfirmed_replies',cl.call(A,'receipt',id=mid,fail=True))
        self.assertEqual(before,cl.db.read_bytes())

    def test_per_call_mode_gate(self):
        import modes
        cl = self.connect()
        root = cl.db.parent
        config = modes.load(root)
        for restricted in ('lite','standard'):
            config['sessions'][A]=restricted
            modes.replace(root/modes.CONFIG,config)
            before=cl.db.read_bytes()
            cl.call(A,'send',target=C,text='stop',fail=True)
            cl.call(A,'resolve',target=C,fail=True)
            self.assertEqual(before,cl.db.read_bytes())
            self.assertEqual(cl.call(B,'send',target=C,text='authorized')['mode'],'advanced')

    def test_cli_parity(self):
        cl = self.connect()
        def cli(*args):
            env=dict(cl.env,CODEX_THREAD_ID=A.split(':')[1])
            return json.loads(subprocess.check_output([sys.executable,'-IB',str(SCRIPTS/'hrelay.py'),*args],
                                                      env=env,timeout=5))
        cli_addr=cli('resolve',D)
        self.assertEqual(cl.call(A,'resolve',target=D),cli_addr)
        mid=new_id()
        self.assertEqual(cl.call(A,'send',id=mid,target=D,text='x',dry_run=True),
                         cli('send',D,'x','--id',mid,'--dry-run'))
        cl.call(A,'send',id=mid,target=D,text='x',fail=True)
        self.assertFalse(any(self.home.rglob('wake.sock')))
        parent=cl.call(A,'send',target=C,text='check')['id']
        self.assertEqual(cli('receipt',parent),cl.call(A,'receipt',id=parent))
        legacy = new_id()
        with closing(sqlite3.connect(cl.db)) as db, db:
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',
                       (legacy,C,A,None,'queued',int(time.time())))
        cl.call(A,'receipt',id=legacy,fail=True)
        cl.call(A,'reply',reply_to=legacy,text='unbound',fail=True)
        with closing(sqlite3.connect(cl.db)) as db, db:
            db.execute('UPDATE messages SET ts=0')
        before = cl.db.read_bytes()
        cli('aliases')
        cl.call(A,'receipt',id=parent,fail=True)
        self.assertEqual(before,cl.db.read_bytes())
        cli('register','maintenance-test')
        self.assertEqual(before,cl.db.read_bytes())
        cli('send',C,'retention','--dry-run')  # durable access now performs maintenance
        with closing(sqlite3.connect(cl.db)) as db, db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM message_scopes').fetchone()[0],0)


if __name__=='__main__':
    unittest.main(verbosity=2)
