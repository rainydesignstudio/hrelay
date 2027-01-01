"""Local tests only. No real credential, sidecar, chat or model is used."""
from contextlib import closing
import json, os, pathlib, sqlite3, subprocess, sys, tempfile, time, unittest, uuid
from unittest.mock import patch
sys.dont_write_bytecode=True
S=pathlib.Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(S))
import hrelay, relay_core, ag_host, links

CX='codex:'+str(uuid.uuid4())
AG='ag:'+str(uuid.uuid4())
DS='dsh:session-'+str(uuid.uuid4())
OTHER='codex:'+str(uuid.uuid4())
ENV={'codex':'CODEX_THREAD_ID','ag':'ANTIGRAVITY_CONVERSATION_ID','dsh':'DSH_SESSION_ID'}
def addr(v):return tuple(v.split(':',1))
class RelayTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(temp.cleanup)
        self.home=pathlib.Path(temp.name)
        self.state=self.home/'.local/share/harness-relay'
        self.cmd(CX,'mode','default','standard')
    def env(self,host):
        h,uid=addr(host)
        return {'HOME':str(self.home),'PATH':'/opt/homebrew/bin:/usr/bin:/bin',ENV[h]:uid}
    def cmd(self,host,*args,fail=None):
        t=subprocess.run([sys.executable,'-B',str(S/'hrelay.py'),*args],capture_output=True,text=True,env=self.env(host),timeout=6)
        if fail:
            self.assertNotEqual(t.returncode,0)
            self.assertIn(fail,t.stderr)
            return
        self.assertEqual(t.returncode,0,t.stderr)
        return json.loads(t.stdout)
    def test_roundtrip(self):
        self.assertEqual(self.cmd(DS,'whoami')['address'],DS)
        self.cmd(DS,'register','test')
        for peer in [CX,OTHER]:
            args=('link','enable',DS,peer)
            self.cmd(DS,*args,'--confirm',self.cmd(DS,*args)['confirm'])
        self.assertEqual(self.cmd(CX,'resolve','dsh:@test')['address'],DS)
        self.assertEqual(self.cmd(CX,'find','dsh','test')[0]['address'],DS)
        self.cmd(DS,'send','@editor','hello','--dry-run',fail='explicitly')
        self.cmd(CX,'send','dsh:@test','abc',fail='not waiting')
        proc=subprocess.Popen([sys.executable,'-B',str(S/'hrelay.py'),'receive','--from',CX,'--timeout','8'],
            env=self.env(DS),text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            for _ in range(160):
                if list(self.state.glob('ds-*.sock')):break
                time.sleep(.02)
            self.cmd(DS,'receive','--from',CX,fail='already waiting')
            self.cmd(OTHER,'send',DS,'not admitted',fail='another peer')
            msg='收到吗？\nunique-payload '+str(uuid.uuid4())
            mid=self.cmd(CX,'send',DS,msg,'--dry-run')['id']
            self.assertEqual(self.cmd(CX,'send',DS,msg,'--id',mid)['state'],'delivered')
            out,err=proc.communicate(timeout=4)
            self.assertEqual(proc.returncode,0,err)
            envelope=json.loads(out.splitlines()[1])
            self.assertEqual((envelope['sender'],envelope['recipient'],envelope['text']),(CX,DS,msg))
            self.assertEqual(self.cmd(DS,'reply',mid,'echo','--dry-run')['target'],CX)
            self.cmd(OTHER,'reply',mid,'wrong','--dry-run',fail='only the addressed')
            self.cmd(CX,'send',DS,msg,'--id',mid,fail='duplicate id')
            self.assertFalse(list(self.state.glob('*.sock')))
            self.assertNotIn(msg.encode(),(self.state/'routes.sqlite3').read_bytes())
            self.assertEqual(self.cmd(CX,'receipt',mid)['state'],'delivered')
        finally:
            if proc.poll() is None:proc.kill();proc.communicate()
    def test_boundaries(self):
        self.cmd(CX,'receive','--from',CX,fail='inside DSH')
        opts=('link','enable',DS,CX)
        self.cmd(DS,*opts,'--confirm',self.cmd(DS,*opts)['confirm'])
        self.cmd(DS,'receive','--from',CX,'--timeout','1',fail='timed out')
        self.cmd(CX,'send','dsh:'+CX.split(':')[1],'x','--dry-run',fail='session-UUID')
        self.cmd(CX,'send',DS,' ',fail='plain text')
        self.cmd(CX,'send',DS,'测'*5500,fail='plain text')
        with patch.dict(os.environ,{**self.env(CX),**self.env(DS)},clear=True):
            with self.assertRaises(relay_core.RelayError):hrelay.current()
    def test_only_different_host_types(self):
        # Compare host types, even for distinct sessions on the same host.
        mid, parent = '1' * 24, '2' * 24
        for source in (CX, AG, DS):
            for target in (CX, AG, DS):
                src, dst = addr(source), addr(target)
                if src[0] == dst[0]:
                    dst = (src[0], ('session-' if src[0] == 'dsh' else '') + str(uuid.uuid4()))
                for reply_to in (None, parent):
                    with self.subTest(sender=src[0], recipient=dst[0], reply=bool(reply_to)):
                        if src[0] == dst[0]:
                            with self.assertRaisesRegex(relay_core.RelayError, 'bad routing'):
                                relay_core.envelope(src, dst, mid, 'sample', reply_to)
                        else:
                            packet = relay_core.envelope(src, dst, mid, 'sample', reply_to)
                            self.assertEqual(json.loads(packet.splitlines()[1]).get('reply_to'), reply_to)

    def test_transports(self):
        with closing(sqlite3.connect(':memory:')) as db, db:
            db.execute('CREATE TABLE messages (mid TEXT PRIMARY KEY,src,dst,parent,state,ts)')
            links.install(db)
            for pair in ((AG,CX),(CX,DS),(DS,AG)):
                links.transition(db,'enable',pair,links.transition(db,'enable',pair)['confirm'])
            with patch.object(hrelay,'cx_path',return_value='sim'),patch.object(hrelay,'run_cli',return_value=b'') as run,patch.object(hrelay,'rpc') as rpc:
                rpc.side_effect=lambda **kw: {'senders':['dsh','codex'],'agentapi':True,'link':1,'instance':'test','version':hrelay.VERSION} if kw['op']=='status' else {'id':addr(AG)[1],'state':'accepted'}
                for src in [CX,DS]:
                    r=hrelay.send(db,addr(src),addr(AG),'test')
                    self.assertEqual(r['state'],'accepted')
                    self.assertEqual(rpc.call_args.kwargs['origin'],addr(src)[0])
                for src in [AG,DS]:
                    self.assertEqual(hrelay.send(db,addr(src),addr(CX),'test')['state'],'queued')
                    self.assertEqual(json.loads(run.call_args.args[0][-1].splitlines()[1])['sender'],src)
                rpc.side_effect=lambda **kw:{'online':True}
                with self.assertRaisesRegex(relay_core.RelayError,'restart'):hrelay.send(db,addr(DS),addr(AG),'test')
            with patch.object(ag_host,'run_cli') as run:
                for src in [CX,DS]:
                    with self.assertRaises(relay_core.RelayError):
                        ag_host.handle(dict(op='send',uid=addr(AG)[1],src=addr(src)[1],origin=addr(src)[0],mid='1'*24,text='hello'))
                run.assert_not_called()

class PairTest(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(t.cleanup)
        self.home=pathlib.Path(t.name)
        self.state=self.home/'.local/share/harness-relay'
        self.store=self.state/'routes.sqlite3'
        if self._testMethodName!='test_off_and_pinned_preview':
            self.activate()

    def activate(self):
        self.cli('mode','default','standard')
        # Seed a durable schema for legacy and transport unit fixtures.
        with closing(hrelay.connect(self.state.resolve())):
            pass

    def cli(self,*args,actor=None,error=None):
        env={'HOME':str(self.home),'PATH':'/usr/bin:/bin'}
        if actor:
            h,i=addr(actor)
            env[ENV[h]]=i
        p=subprocess.run([sys.executable,'-IB',str(S/'hrelay.py'),*args],
                         env=env,capture_output=True,text=True,timeout=6)
        self.assertEqual(p.returncode,int(error is not None),(p.stdout,p.stderr))
        result=json.loads(p.stderr if error else p.stdout)
        if error:self.assertEqual(result['code'],error)
        return result

    def enable(self,one=CX,two=AG):
        args=('link','enable',one,two)
        plan=self.cli(*args)
        self.assertIn('archived',plan['warning'])
        self.assertFalse(plan['changed'])
        result=self.cli(*args,'--confirm',plan['confirm'])
        self.assertTrue(result['changed'])
        self.assertEqual(result['state'],'enabled')
        return plan['confirm']

    def test_off_and_pinned_preview(self):
        self.assertEqual(self.cli('link','status'),[])
        self.assertFalse(self.state.exists())
        self.activate()
        self.cli('register','pilot',actor=AG)
        self.cli('link','enable',OTHER,CX,error='REQUEST_FAILED')
        self.cli('link','enable',CX,'ag:pilot',error='REQUEST_FAILED')
        self.cli('find','ag','pilot')
        self.cli('send','ag:@pilot','sample',actor=CX,error='LINK_REQUIRED')
        preview=self.cli('link','enable',CX,'ag:@pilot')
        self.assertEqual(preview['pair'],sorted([CX,AG]))
        self.cli('link','revoke',AG,CX)
        self.cli('link','enable',CX,'ag:@pilot','--confirm',preview['confirm'],error='REQUEST_FAILED')
        old=self.enable(CX,'ag:@pilot')
        self.cli('link','pause',AG,CX)
        self.cli('link','enable',CX,AG,'--confirm',old,error='REQUEST_FAILED')
        self.cli('send',CX,'message',actor=AG,error='LINK_PAUSED')
        self.cli('send',AG,'message',actor=CX,error='LINK_PAUSED')
        self.cli('unregister','pilot',actor=AG)
        alternate='ag:'+str(uuid.uuid4())
        self.cli('register','pilot',actor=alternate)
        self.cli('send','ag:@pilot','message',actor=CX,error='LINK_REQUIRED')
        self.assertEqual(self.cli('link','status'),[{'pair':sorted([CX,AG]),'state':'paused'}])
        ticket=self.cli('link','enable',CX,AG)['confirm']
        self.cli('link','pause',AG,CX)
        self.cli('link','enable',CX,AG,'--confirm',ticket,error='REQUEST_FAILED')

    def test_default_off_pair_isolation_and_reopen(self):
        self.enable()
        self.enable(OTHER,AG)
        self.assertFalse(self.cli('link','enable',AG,CX)['changed'])
        self.cli('link','pause',CX,AG)
        self.cli('send',AG,'x','--dry-run',actor=CX,error='LINK_PAUSED')
        self.assertEqual(self.cli('send',OTHER,'x','--dry-run',actor=AG)['state'],'dry-run')
        self.enable(AG,CX)
        self.assertEqual(self.cli('send',CX,'x','--dry-run',actor=AG)['state'],'dry-run')
        self.cli('link','revoke',AG,CX)
        self.assertEqual(len(self.cli('link','status')),1)
        self.cli('send',CX,'x','--dry-run',actor=AG,error='LINK_REQUIRED')
        before=self.store.read_bytes()
        self.cli('link','status')
        self.assertEqual(self.store.read_bytes(),before)

    def test_old_history_readable_never_authorizes_a_reply(self):
        self.cli('register','caller',actor=CX)
        with closing(sqlite3.connect(self.store)) as db, db:
            db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',
                       ('1'*24,CX,AG,None,'accepted',int(time.time())))
        self.enable()
        self.assertEqual(self.cli('receipt','1'*24,actor=AG)['state'],'accepted')
        self.cli('reply','1'*24,'x','--dry-run',actor=AG,error='LINK_CHANGED')

    def test_pause_resume_and_new_incarnation(self):
        self.enable()
        mid='c'*24
        with closing(sqlite3.connect(self.store)) as db,patch.object(hrelay,'cx_path',return_value='fake'),patch.object(hrelay,'run_cli') as sink:
            hrelay.send(db,addr(AG),addr(CX),'once',mid)
            self.cli('link','pause',CX,AG)
            self.cli('reply',mid,'echo',actor=CX,error='LINK_PAUSED')
            self.enable()
            self.assertEqual(self.cli('reply',mid,'echo','--dry-run',actor=CX)['reply_to'],mid)
            self.cli('link','revoke',CX,AG)
            self.enable()
            self.cli('reply',mid,'echo',actor=CX,error='LINK_CHANGED')
            self.assertEqual(self.cli('receipt',mid,actor=CX)['state'],'queued')
            self.cli('send',CX,'same','--id',mid,actor=AG,error='DUPLICATE_ID')
            sink.assert_called_once()

    def test_pause_during_approval_before_reservation(self):
        self.enable()
        with closing(sqlite3.connect(self.store)) as db:
            def changed(target):
                self.cli('link','pause',CX,AG)
                self.enable()
                return None
            with self.assertRaisesRegex(relay_core.RelayError,'Link changed'):
                hrelay.send(db,addr(AG),addr(CX),'sample',authorize=changed)
            self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone()[0],0)

    def test_sidecar_stops_stale_unbound_or_duplicate(self):
        self.enable()
        with closing(sqlite3.connect(self.store)) as db,patch.object(ag_host,'AG','test-agentapi'),patch.object(ag_host,'STATE',self.state),patch.object(ag_host,'run_cli',return_value=b'') as sink:
            def reserve(n,alias=None):
                m=str(n)*24
                tick=links.ticket(db,CX,AG,alias=alias)
                with db:
                    db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(m,CX,AG,None,'pending',int(time.time())))
                    links.bind(db,m,CX,AG,None,alias,tick)
                return dict(op='link-send',version=hrelay.VERSION,origin='codex',link=1,instance=ag_host.INSTANCE,
                            mid=m,src=addr(CX)[1],uid=addr(AG)[1],text='private')
            pending=reserve(1)
            self.cli('link','pause',AG,CX);self.enable()
            with self.assertRaises(relay_core.RelayError):ag_host.handle(pending)
            self.cli('register','writer',actor=AG)
            drift=reserve(2,'ag:@writer')
            self.cli('unregister','writer',actor=AG)
            with self.assertRaises(relay_core.RelayError):ag_host.handle(drift)
            current=reserve(3)
            for forged in [dict(version='unknown'),dict(instance='old'),dict(mid='4'*24),dict(op='send'),dict(link=0),dict(src=addr(OTHER)[1])]:
                with self.assertRaises(relay_core.RelayError):ag_host.handle(dict(current,**forged))
            sink.assert_not_called()
            self.assertEqual(ag_host.handle(current)['state'],'accepted')
            with self.assertRaises(relay_core.RelayError):ag_host.handle(current)
            sink.assert_called_once()

    def test_restart_five_direct_rounds(self):
        self.cli('register','pilot',actor=AG)
        self.enable(CX,'ag:@pilot')
        initial=self.cli('link','status')
        sent=[]
        def capture(cmd,env=None):
            sent.append(json.loads(cmd[-1].splitlines()[1]))
            return b''
        # Repeat using fresh DB connections and a new receiver instance. No probe or model.
        with patch.object(ag_host,'STATE',self.state),patch.object(ag_host,'AG','synthetic'),patch.object(hrelay,'rpc',side_effect=lambda **r:ag_host.handle(r)),patch.object(ag_host,'run_cli',capture),patch.object(hrelay,'run_cli',capture),patch.object(hrelay,'cx_path',return_value='fake'),patch.object(ag_host,'INSTANCE',uuid.uuid4().hex):
            for n in range(5):
                if n==2:ag_host.INSTANCE=uuid.uuid4().hex
                with closing(sqlite3.connect(self.store)) as db:
                    dst=hrelay.resolve(db,'ag:@pilot')
                    m=hrelay.send(db,addr(CX),dst,'test payload',alias='ag:@pilot')
                    r=hrelay.send(db,addr(AG),addr(CX),'test reply',parent=m['id'])
                    self.assertEqual(sent[-1]['reply_to'],sent[-2]['id'])
                    self.assertEqual((m['state'],r['state']),('accepted','queued'))
        self.assertEqual(len({x['id'] for x in sent}),10)
        self.assertEqual(self.cli('link','status'),initial)
        self.assertNotIn(b'test payload',self.store.read_bytes())


class QueryTest(unittest.TestCase):
    """Every path is private to this test, including the CLI's implicit HOME."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name).resolve()
        self.path = self.home/'.local/share/harness-relay/routes.sqlite3'
        self.mid, self.rid = 'a'*24, 'b'*24
        self.env = dict(HOME=str(self.home), PATH='/usr/bin:/bin', CODEX_THREAD_ID=addr(CX)[1])
        cli=patch.object(hrelay,'cx_path',return_value='synthetic')
        cli.start();self.addCleanup(cli.stop)

    def invoke(self, *args, error=None, env=None):
        proc = subprocess.run([sys.executable,'-IB',str(S/'hrelay.py'),*args],
                              capture_output=True,text=True,timeout=8,env=env or self.env)
        self.assertEqual(proc.returncode, int(error is not None), proc.stderr)
        if error:
            self.assertFalse(proc.stdout)
            record = json.loads(proc.stderr)
            self.assertEqual(record['code'], error)
            self.assertTrue(record['next'])
            self.assertNotIn(str(self.home),proc.stderr)
            return record
        self.assertFalse(proc.stderr)
        return json.loads(proc.stdout)

    def fixture(self, state='queued'):
        self.invoke('mode','default','standard')
        with closing(hrelay.connect(self.path.parent)):
            pass
        self.invoke('register','origin')
        for peer in (AG,DS):
            opts=('link','enable',CX,peer)
            self.invoke(*opts,'--confirm',self.invoke(*opts)['confirm'])
        db=sqlite3.connect(self.path)
        self.addCleanup(db.close)
        with db:
            now=int(time.time())
            db.executemany('INSERT INTO messages VALUES (?,?,?,?,?,?)',[
                (self.mid,CX,AG,None,'accepted',now),
                (self.rid,AG,CX,self.mid,state,now)])
        return db

    def pair(self, rid=None):
        return self.invoke('receipt',self.mid,'--reply-id',rid or self.rid)

    def test_no_creation_and_distinct_failures(self):
        for args in [('aliases',),('receipt',self.mid)]:
            self.invoke(*args,error='STORE_MISSING')
        self.assertFalse(self.path.parent.parent.exists())
        self.path.parent.mkdir(mode=0o700,parents=True)
        self.path.write_bytes(b'not a database')
        self.invoke('aliases',error='STORE_INVALID')
        self.assertEqual(self.path.read_bytes(),b'not a database')
        self.path.unlink()
        self.path.symlink_to(self.home/'absent')
        self.invoke('receipt',self.mid,error='REQUEST_FAILED')
        self.assertFalse((self.home/'absent').exists())

    def test_diagnostics_are_observations_not_grants(self):
        self.assertEqual(self.invoke('whoami')['address'],CX)
        status=self.invoke('status')
        self.assertFalse(status['ag']['online'])
        obs=status['observation']
        self.assertEqual(obs['source'],'local_status')
        self.assertEqual(obs['target'],'relay_endpoints')
        self.assertEqual(obs['turn_permissions'],'unknown')
        self.assertEqual(obs['command_approval'],'unknown')
        self.assertFalse(self.path.parent.exists())
        self.assertEqual(self.invoke('resolve',AG)['address'],AG)

    def test_read_only_directory_and_explicit_state(self):
        self.fixture()
        isolated=self.home/'private ?#%'
        self.path.parent.rename(isolated)
        for options in (('--state-dir',str(isolated)),()):
            if not options:
                isolated.rename(self.path.parent)
            p=isolated if options else self.path.parent
            f=p/'routes.sqlite3'
            f.chmod(0o400)
            p.chmod(0o500)
            def image():
                return (sorted(q.name for q in p.iterdir()), p.stat().st_mtime_ns,
                        f.stat().st_mtime_ns, f.stat().st_mode, f.read_bytes())
            try:
                before=image()
                self.assertEqual(self.invoke(*options,'aliases'),{'codex:@origin':CX})
                self.assertEqual(self.invoke(*options,'receipt',self.mid)['replies'], [self.rid])
                res=self.invoke(*options,'receipt',self.mid,'--reply-id',self.rid)
                self.assertEqual(res['reply_check']['result'],'matched')
                self.assertEqual(before,image())
            finally:
                p.chmod(0o700)
                f.chmod(0o600)

    def test_unreadable(self):
        self.fixture()
        self.path.chmod(0)
        try:
            if os.access(self.path,os.R_OK):
                with patch.object(pathlib.Path,'open',side_effect=PermissionError):
                    with self.assertRaises(PermissionError) as exc:
                        hrelay.reader(self.path.parent)
                self.assertEqual(hrelay.feedback(exc.exception)['code'],'ACCESS_DENIED')
            else:
                self.invoke('receipt',self.mid,error='ACCESS_DENIED')
        finally:
            self.path.chmod(0o600)

    def test_schema_missing_and_wal_do_not_repair(self):
        self.path.parent.mkdir(mode=0o700,parents=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE incomplete(x)')
            before=self.path.read_bytes()
            self.invoke('aliases',error='STORE_INVALID')
            self.invoke('receipt',self.mid,error='STORE_INVALID')
            self.assertEqual(before,self.path.read_bytes())
            db.execute('PRAGMA journal_mode=WAL')
        before=list(self.path.parent.iterdir())
        self.invoke('receipt',self.mid,error='STORE_INVALID')
        self.assertEqual(before,list(self.path.parent.iterdir()))

    def test_ttl_edge_and_expired_replies(self):
        db=self.fixture()
        boundary=hrelay.cutoff()
        with db:
            db.execute('UPDATE messages SET ts=?',(boundary,))
        with hrelay.reader(self.path.parent) as read:
            rec=hrelay.receipt(read,self.mid,since=boundary,reply_id=self.rid)
            self.assertEqual(rec['reply_check']['result'],'matched')
            with self.assertRaises(relay_core.RelayError):
                hrelay.receipt(read,self.mid,since=boundary+1)
        read.close()
        with db:
            db.execute('UPDATE messages SET ts=? WHERE mid=?',(int(time.time()),self.mid))
            db.execute('UPDATE messages SET ts=0 WHERE mid=?',(self.rid,))
        before=self.path.read_bytes()
        self.invoke('receipt',self.rid,error='RECEIPT_NOT_FOUND')
        rec=self.pair()
        self.assertEqual(rec['replies'],[])
        self.assertEqual(rec['reply_check']['result'],'not_found')
        self.assertEqual(before,self.path.read_bytes())
        self.invoke('register','later')
        self.assertEqual(before,self.path.read_bytes())
        self.invoke('send',AG,'retention','--dry-run')
        self.assertIsNone(db.execute('SELECT mid FROM messages WHERE mid=?',(self.rid,)).fetchone())

    def test_reply_states_and_conflicts(self):
        db=self.fixture()
        for state in ['pending','unknown','accepted','queued','delivered']:
            with db:
                db.execute('UPDATE messages SET state=? WHERE mid=?',(state,self.rid))
            base=self.invoke('receipt',self.mid)
            pair=self.pair()
            extra=pair.pop('reply_check')
            self.assertEqual(pair,base)
            self.assertEqual(extra['state'],state)
            self.assertEqual(extra['result'],state if state in ('pending','unknown') else 'matched')
            if state in ('pending','unknown'):
                self.assertEqual(extra['next'],'check_original_record')
                self.assertEqual(base['replies'],[])
        self.assertEqual(self.pair('e'*24)['reply_check']['result'],'not_found')
        for field,value in [('parent','d'*24),('src',OTHER)]:
            with db:
                db.execute('UPDATE messages SET parent=?,src=? WHERE mid=?',(self.mid,AG,self.rid))
                db.execute('UPDATE messages SET '+field+'=? WHERE mid=?',(value,self.rid))
            answer=self.pair()
            self.assertEqual(answer['reply_check']['result'],'needs_review')
            self.assertNotIn('state',answer['reply_check'])
            self.assertNotIn(value,json.dumps(answer))
        for bad in [self.mid,'bad','']:
            self.invoke('receipt',self.mid,'--reply-id',bad,error='REQUEST_FAILED')

    def test_single_id_counts_only_visible_ordinary_attempts(self):
        db=self.fixture()
        self.assertNotIn('unconfirmed_replies',self.invoke('receipt',self.mid))
        now=int(time.time())
        with db:
            db.executemany('INSERT INTO messages VALUES(?,?,?,?,?,?)',[
                ('1'*24,AG,CX,self.mid,'pending',now),
                ('2'*24,AG,CX,self.mid,'unknown',now),
                ('3'*24,AG,CX,self.mid,'unknown',now),
                ('4'*24,AG,CX,self.mid,'pending',now-31*86400),
                ('5'*24,AG,OTHER,self.mid,'unknown',now),
                ('6'*24,CX,AG,self.mid,'pending',now),
                ('7'*24,AG,CX,self.rid,'pending',now),
                ('8'*24,AG,CX,self.mid,'pending',now),
                ('9'*24,AG,CX,self.mid,'pending',now)])
            db.execute('INSERT INTO message_scopes VALUES(?,?)',('8'*24,'other-scope'))
            db.execute('INSERT INTO handoffs VALUES(?,?)',('9'*24,'{}'))
        snapshot=self.path.read_bytes()
        result=self.invoke('receipt',self.mid)
        self.assertEqual(result['replies'],[self.rid])
        self.assertEqual(result['unconfirmed_replies'],dict(pending=1,unknown=2))
        self.assertEqual(result,self.invoke('receipt',self.mid,env=dict(
            HOME=str(self.home),ANTIGRAVITY_CONVERSATION_ID=addr(AG)[1])))
        self.assertFalse(any(str(i)*24 in json.dumps(result) for i in range(1,10)))
        joint=self.pair('1'*24)
        self.assertEqual(joint.pop('reply_check')['result'],'pending')
        self.assertEqual(joint,result)
        for env in (dict(HOME=str(self.home)),dict(self.env,CODEX_THREAD_ID=addr(OTHER)[1]),
                    dict(self.env,ANTIGRAVITY_CONVERSATION_ID=addr(AG)[1])):
            self.assertNotIn('unconfirmed_replies',self.invoke('receipt',self.mid,env=env))
        self.assertEqual(snapshot,self.path.read_bytes())

    def test_late_receipt_changes_visibility_without_replay(self):
        db=self.fixture('unknown')
        first=self.invoke('receipt',self.mid)
        self.assertEqual(first['replies'],[])
        self.assertEqual(first['unconfirmed_replies'],dict(pending=0,unknown=1))
        relay_core.save_outcome(db,self.rid,'queued')
        last=self.invoke('receipt',self.mid)
        self.assertNotIn('unconfirmed_replies',last)
        self.assertEqual(last['replies'],[self.rid])
        self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone(),(2,))

    def test_disconnect_before_any_delivery_and_during_dispatch(self):
        self.invoke('mode','default','standard')
        mid='c'*24
        opts=('link','enable',CX,AG)
        self.invoke(*opts,'--confirm',self.invoke(*opts)['confirm'])
        err=self.invoke('send',AG,'sample','--id',mid,error='RECEIVER_UNAVAILABLE')
        self.assertEqual(err['id'],mid)
        self.invoke('receipt',mid,error='RECEIPT_NOT_FOUND')
        with closing(sqlite3.connect(self.path)) as db, db, patch.object(hrelay,'run_cli',side_effect=KeyboardInterrupt) as sink:
            with self.assertRaises(relay_core.RelayError) as raised:
                hrelay.send(db,addr(AG),addr(CX),'test',mid)
            self.assertEqual((raised.exception.code,raised.exception.mid),('DELIVERY_UNCERTAIN',mid))
            self.assertEqual(self.invoke('receipt',mid)['state'],'unknown')
            with self.assertRaisesRegex(relay_core.RelayError,'duplicate id'):
                hrelay.send(db,addr(AG),addr(CX),'test',mid)
            sink.assert_called_once()

    def test_cli_and_mcp_domains_never_join(self):
        db=self.fixture()
        with db:
            db.execute('INSERT INTO message_scopes VALUES (?,?)',(self.rid,'private-placeholder'))
        answer=self.pair()
        self.assertEqual(answer['replies'],[])
        self.assertNotIn('state',answer['reply_check'])
        self.assertNotIn('private-placeholder',json.dumps(answer))
        with db:
            db.execute('INSERT INTO message_scopes VALUES (?,?)',(self.mid,'private-placeholder'))
        self.invoke('receipt',self.mid,'--reply-id',self.rid,error='REQUEST_FAILED')

    def test_single_snapshot_for_both_ids(self):
        other=self.fixture()
        other.execute('PRAGMA busy_timeout=0')
        read=hrelay.reader(self.path.parent)
        try:
            self.assertTrue(read.in_transaction)
            self.assertEqual(read.execute('PRAGMA query_only').fetchone(),(1,))
            orig=hrelay.message(read,self.mid)
            other.execute("UPDATE messages SET state='unknown' WHERE mid=?",(self.rid,))
            with self.assertRaises(sqlite3.OperationalError):
                other.commit()
            pair=hrelay.receipt(read,self.mid,record=orig,reply_id=self.rid)
            self.assertEqual(pair['reply_check']['state'],'queued')
        finally:
            read.close()
        other.commit()
        self.assertEqual(self.pair()['reply_check']['state'],'unknown')

    def test_feedback_preserves_uncertainty_and_redacts_body(self):
        self.fixture()
        self.invoke('send',DS,'message',error='RECEIVER_UNAVAILABLE')
        dup=self.invoke('send',DS,'changed','--id',self.mid,error='DUPLICATE_ID')
        self.assertEqual(dup['id'],self.mid)
        with closing(sqlite3.connect(self.path)) as db, db, patch.object(hrelay,'run_cli',side_effect=TimeoutError('hidden body')):
            with self.assertRaises(relay_core.RelayError) as exc:
                hrelay.send(db,addr(AG),addr(CX),'hidden body','9'*24)
            error=hrelay.feedback(exc.exception)
            self.assertNotIn('hidden body',json.dumps(error))
            self.assertEqual(error['code'],'DELIVERY_UNCERTAIN')
            self.assertEqual(error['id'],'9'*24)
            self.assertEqual(error['next'],'check_original_record')
            self.assertEqual(hrelay.message(db,'9'*24)['state'],'unknown')

    def test_transport_success_with_failed_local_update_keeps_id(self):
        db=self.fixture()
        db.execute("CREATE TRIGGER stop_update BEFORE UPDATE ON messages "
                   "BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        mid='8'*24
        with patch.object(hrelay,'run_cli',return_value=b'') as dispatch:
            with self.assertRaises(relay_core.RelayError) as exc:
                hrelay.send(db,addr(AG),addr(CX),'sample',mid)
            result=hrelay.feedback(exc.exception)
            self.assertEqual((result['code'],result['id']),('DELIVERY_UNCERTAIN',mid))
            self.assertEqual(self.invoke('receipt',mid)['state'],'pending')
            with self.assertRaisesRegex(relay_core.RelayError,'duplicate id'):
                hrelay.send(db,addr(AG),addr(CX),'sample',mid)
            dispatch.assert_called_once()

if __name__=='__main__':unittest.main(verbosity=2)
