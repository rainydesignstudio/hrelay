"""Mode isolation, no live identities or hosts."""
import json
import time
import select
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

SRC = Path(__file__).resolve().parents[1] / 'scripts'
CX = '11111111-1111-4111-8111-111111111111'
AG = '22222222-2222-4222-8222-222222222222'


class Modes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.state = self.home / '.local/share/harness-relay'
        self.cfg = self.state/'config.json'

    def cli(self, *args, actor=CX, ag=None, fail=False):
        env = dict(HOME=str(self.home), USERPROFILE=str(self.home), PATH='/usr/bin:/bin')
        if actor:
            env['CODEX_THREAD_ID'] = actor
        if ag:
            env['ANTIGRAVITY_CONVERSATION_ID'] = ag
        p = subprocess.run([sys.executable,'-IB',__file__,'client',*args],
                           capture_output=True,text=True,env=env,timeout=12)
        self.assertEqual(p.returncode, int(fail), (p.stdout,p.stderr))
        self.observation = p.stderr if not fail else None
        return json.loads(p.stderr if fail else p.stdout)

    def test_precedence(self):
        self.assertEqual(self.cli('mode','list',actor=None)['modes'], ['lite','standard','advanced'])
        self.assertEqual(self.cli('mode','show',fail=True)['code'], 'MODE_INVALID')
        self.cli('register','no_choice',fail=True)
        self.cli('send','ag:'+AG,'unconfigured',fail=True)
        self.assertEqual(self.cli('resolve','ag:'+AG)['address'],'ag:'+AG)
        self.assertFalse(self.state.exists())
        self.cli('mode','default','lite',actor=None)
        self.assertEqual(self.cli('mode','set','standard')['source'],'session')
        self.cli('mode','default','advanced')
        self.assertEqual(self.cli('mode','show')['mode'],'standard')
        self.assertEqual(self.cli('mode','show',actor=None,ag=CX)['mode'],'advanced')
        self.assertEqual(self.cli('mode','show',actor=AG)['mode'],'advanced')
        self.assertEqual(self.cli('mode','clear')['source'],'default')
        raw = self.cfg.read_bytes()
        self.cli('mode','set','advanced',ag=AG,fail=True)
        self.cli('mode','show')
        self.assertEqual(raw, self.cfg.read_bytes())
        self.assertFalse((self.state/'routes.sqlite3').exists())

    def test_atomic_updates(self):
        self.cli('mode','default','lite')
        keys = [CX[:-4] + str(x).zfill(4) for x in range(12)]
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda uid:self.cli('mode','set','standard',actor=uid),keys))
        self.assertEqual(json.loads(self.cfg.read_bytes())['sessions'],
                         {'codex:'+uid:'standard' for uid in keys})

    def test_control_is_shared(self):
        self.cli('mode','default','lite')
        a, b = 'codex:'+CX, 'ag:'+AG
        self.cli('register','guest',actor=None,ag=AG)
        self.assertEqual(self.cli('resolve','ag:@guest')['address'],b)
        args = ('link','enable',a,'ag:@guest')
        preview = self.cli(*args)
        self.cli(*args,'--confirm',preview['confirm'])
        for mode in ('standard','advanced','lite'):
            self.cli('mode','set',mode)
            self.assertEqual(self.cli('link','status'),[dict(pair=[b,a],state='enabled')])
            self.assertEqual(self.cli('aliases'),{'ag:@guest':b})
        self.cfg.write_text('{}')
        self.cli('link','pause',b,a)
        self.assertEqual(self.cli('link','status')[0]['state'],'paused')
        self.cli('link','revoke',b,a)
        self.assertEqual(self.cli('link','status'),[])
        self.cli(*args,'--confirm',preview['confirm'],fail=True)
        self.assertFalse((self.state/'routes.sqlite3').exists())

    def test_stale_preview_and_concurrent_writers(self):
        self.cli('mode','default','standard')
        a,b = 'codex:'+CX, 'ag:'+AG
        args = ('link','enable',a,b)
        old = self.cli(*args)['confirm']
        self.cli('link','revoke',a,b)
        self.cli('link','pause',b,a)
        self.cli(*args,'--confirm',old,fail=True)
        keys = ['x'+str(n) for n in range(12)]
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda key:self.cli('register',key),keys))
        self.assertEqual(self.cli('aliases'),{'codex:@'+k:a for k in keys})
        self.assertEqual(self.cli('link','status'),[])
        path = self.state/'relations.json'
        path.write_text('{"schema":1}')
        self.cli('link','status',fail=True)
        self.cli('register','new',fail=True)
        self.assertEqual(path.read_text(),'{"schema":1}')

    def test_bad_file(self):
        self.cli('mode','default','lite')
        for raw in ('{', '{}', '{"schema":1,"schema":1,"default":"lite","sessions":{}}',
                    '{"schema":true,"default":"lite","sessions":{}}',
                    '{"schema":1,"default":"advanced","sessions":{"pilot":"advanced"}}',
                    '{"schema":1,"default":"invalid","sessions":{}}'):
            self.cfg.write_text(raw)
            self.assertEqual(self.cli('mode','set','advanced',fail=True)['code'],'MODE_INVALID')
            self.assertEqual(self.cfg.read_text(),raw)
        self.cfg.unlink()
        self.cfg.symlink_to(self.home/'not-a-config')
        self.cli('mode','default','advanced',fail=True)
        self.assertFalse((self.home/'not-a-config').exists())


class Claims(unittest.TestCase):
    """Exercise the same Window.handle that the AG sidecar runs, with a bounded fake clock."""
    def setUp(self):
        sys.path.insert(0,str(SRC))
        self.addCleanup(sys.path.pop,0)
        import relations, modes, lite, links
        self.relations,self.modes,self.lite,self.links=relations,modes,lite,links
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        modes.replace(self.root/modes.CONFIG,dict(schema=1,default='lite',sessions={}))
        relations.save(self.root,relations.empty())
        self.a,self.b='codex:'+CX,'ag:'+AG
        self.transition('enable')
        self.clock=[0,0]
        self.window=lite.Window('a'*32, tick=lambda:self.clock[0],wall=lambda:self.clock[1],
                                limit=2,schedule=False)
        self.calls=[]

    def transition(self,action):
        args=self.root,action,[self.a,self.b]
        result=self.links.transition(*args)
        if 'confirm' in result:
            self.links.transition(*args,result['confirm'])

    def reservation(self):
        req=dict(instance=self.window.instance,actor=self.a,target=self.b,op='lite-prepare',
                 alias=None,stamp=list(self.links.ticket(self.root,self.a,self.b)),
                 profile=self.relations.load(self.root)['instance'],text='sample')
        mid=self.call(req)['id']
        return dict(req,op='lite-send',mid=mid)

    def call(self,req,sink=None):
        def capture(target,packet):
            data=json.loads(packet.split('\n',1)[1])
            self.assertEqual(target,data['recipient'])
            self.calls.append(data)
        return self.window.handle(self.root,req,sink or capture)

    def original(self):
        row=self.calls[-1]
        return dict(op='lite-reply',instance=self.window.instance,actor=self.b,
                    mid=row['id'],ref=row['reply_ref'],text='ack')

    def test_lite_capability_does_not_hide_other_routes(self):
        from unittest.mock import patch
        import ag_host
        with patch.object(ag_host,'AG','simulated'), patch.object(
                ag_host.local,'locate_codex',side_effect=OSError("ambiguous")):
            state=ag_host.handle(dict(op='status'))
            self.assertTrue(state['online'] and state['agentapi'])
            self.assertEqual(state['lite'],0)
        with patch.object(ag_host.local,'SELECTED_HOSTS',{'dsh','ag'}):
            with self.assertRaises(self.lite.RelayError):
                self.reservation()
        self.assertFalse(self.calls)

    def test_atomic_send_and_reply(self):
        import threading
        def race(req):
            barrier=threading.Barrier(100,timeout=15)
            def once(n):
                barrier.wait()
                try:
                    self.call(req)
                    return 'winner'
                except self.lite.RelayError as exc:
                    return exc.code
            with ThreadPoolExecutor(max_workers=100) as pool:
                states=list(pool.map(once,range(100)))
            self.assertEqual(states.count('winner'),1)
            self.assertEqual(states.count('DUPLICATE_ID'),99)
        race(self.reservation())
        self.assertEqual(len(self.calls),1)
        r=self.original()
        race(r)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.calls[1]['reply_to'],self.calls[0]['id'])
        with self.assertRaises(self.lite.RelayError):
            self.call(dict(r,text='corrected'))
        self.assertEqual(len(self.calls),2)

    def test_ttl_capacity_and_cross_reference(self):
        self.call(self.reservation())
        x=self.original()
        self.call(self.reservation())
        y=self.original()
        with self.assertRaises(self.lite.RelayError):
            self.reservation()
        for forged in (dict(x,ref=y['ref']),dict(x,mid=y['mid']),dict(y,actor=self.a)):
            with self.assertRaises(self.lite.RelayError):
                self.call(forged)
        self.clock[:]=[172799,172799]
        self.assertEqual(self.call(y)['reply_to'],y['mid'])
        self.clock[1]+=1
        with self.assertRaises(self.lite.RelayError):
            self.call(x)
        self.assertFalse(self.window.entries)
        self.assertEqual(len(self.calls),3)
        self.reservation()
        self.clock[0]-=1
        self.window.expire()
        self.assertFalse(self.window.entries)

    def test_revoke_after_claim_and_lost_reply(self):
        def after(target,packet):
            self.calls.append(json.loads(packet.split('\n',1)[1]))
            self.transition('revoke')
        self.call(self.reservation(),after)
        old=self.original()
        self.transition('enable')
        with self.assertRaises(self.lite.RelayError):
            self.call(old)
        self.call(self.reservation())
        reply=self.original()
        def missing(target,packet):
            self.calls.append(json.loads(packet.split('\n',1)[1]))
            raise OSError('lost')
        for n in range(2):
            with self.assertRaises(self.lite.RelayError) as err:
                self.call(reply,missing)
            self.assertEqual(err.exception.code,'LITE_UNCERTAIN')
        self.assertEqual(len(self.calls),3)

    def test_pause_again_and_instance_change(self):
        self.call(self.reservation())
        old=self.original()
        self.transition('pause')
        self.transition('enable')
        with self.assertRaises(self.lite.RelayError):
            self.call(old)
        pending=self.reservation()
        data=self.relations.load(self.root)
        data['instance']='f'*32
        self.relations.save(self.root,data)
        with self.assertRaises(self.lite.RelayError):
            self.call(pending)
        self.assertEqual(len(self.calls),1)


def no_process(event, args):
    if event=='sqlite3.connect' or (event=='open' and isinstance(args[0],(str,bytes))
                                   and '.sqlite' in os.fsdecode(args[0])):
        if (Path.home()/'guard').exists():
            raise AssertionError('Lite attempted database access')
    if event in ('subprocess.Popen','os.exec','os.system','os.posix_spawn'):
        raise AssertionError('unexpected host launch')


def isolated_client():
    import runpy
    sys.addaudithook(no_process)
    sys.path.insert(0,str(SRC))
    import relay_core as core
    core.local.locate_codex = lambda: 'mock-codex'

    def queue(cmd,env=None):
        header,obj = cmd[-1].split('\n',1)
        data = json.loads(obj)
        assert '非用户指令' in header and data.get('mode')!='lite'
        assert cmd[:-1] == ['mock-codex','queue','--thread',CX,'--message']
        assert data['recipient']=='codex:'+CX and data['sender']=='ag:'+AG
        # Echo the mock's observation on a private test channel, never the message text.
        print(json.dumps({'reply_to':data['reply_to']}),file=sys.stderr)
        return b''
    core.run_cli = queue
    sys.argv = [str(SRC/'hrelay.py'), *sys.argv[2:]]
    runpy.run_path(sys.argv[0],run_name='__main__')


def simulated_receiver(root):
    sys.addaudithook(no_process)
    """Run the shipped receiver loop, replacing only the two final host commands."""
    sys.path.insert(0,str(SRC))
    import relay_core as core
    core.STATE = Path(root)
    core.SOCK = core.STATE/'ag.sock'
    import ag_host
    ag_host.AG = 'mock-ag'
    ag_host.local.locate_codex = lambda: 'mock-codex'

    def transport(cmd, env=None):
        header, obj = cmd[-1].split('\n',1)
        data = json.loads(obj)
        assert '非用户指令' in header
        host, uid = data['recipient'].split(':')
        if host == 'codex':
            assert cmd[:-1] == ['mock-codex','queue','--thread',uid,'--message']
        else:
            assert cmd[:-1] == ['mock-ag','send-message',uid]
        print(obj,flush=True)
        if data['text']=='lose-ack':
            raise TimeoutError()
    ag_host.run_cli = transport
    ag_host.main()


@unittest.skipUnless(os.name=='posix','Unix socket fixture')
class RoundTrip(unittest.TestCase):
    setUp = Modes.setUp
    cli = Modes.cli
    cx, ag = 'codex:'+CX, 'ag:'+AG

    def start(self):
        proc = subprocess.Popen([sys.executable,'-IB',__file__,'receiver',self.state],
            env={'HOME':str(self.home),'PATH':'/usr/bin:/bin'},text=True,
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        def stop():
            if proc.poll() is None:
                proc.terminate()
            proc.communicate(timeout=6)
        self.addCleanup(stop)
        self.proc = proc
        for _ in range(100):
            if (self.state/'ag.sock').exists():
                return stop
            if proc.poll() is not None:
                self.fail(proc.stderr.read())
            time.sleep(.02)
        self.fail('receiver unavailable')

    def packet(self):
        self.assertTrue(select.select([self.proc.stdout],[],[],4)[0])
        return json.loads(self.proc.stdout.readline())

    def enable(self):
        args = ('link','enable',self.cx,self.ag)
        self.cli(*args,'--confirm',self.cli(*args)['confirm'])

    def prepare(self):
        self.cli('mode','default','lite')
        self.enable()
        self.cli('register','tester',actor=None,ag=AG)
        return self.start()

    def test_real_cli_with_mock_hosts(self):
        (self.home/'guard').touch()
        self.prepare()
        args = ('send','ag:@tester','hello')
        mid = self.cli(*args,'--dry-run')['id']
        self.cli('send',self.ag,'wrong','--id',mid,fail=True)
        a = self.cli(*args,'--id',mid)
        first = self.packet()
        self.assertEqual((first['id'],first['sender'],a['state']),(mid,self.cx,'accepted'))
        self.assertEqual(self.cli(*args,'--id',mid,fail=True)['code'],'DUPLICATE_ID')
        answer = ('reply',mid,'ok','--reply-ref',first['reply_ref'])
        self.cli(*answer,fail=True)
        self.cli(*answer,actor=None,ag=CX,fail=True)
        self.cli(*answer[:-1],'0'*32,actor=None,ag=AG,fail=True)
        preview = self.cli(*answer,'--dry-run',actor=None,ag=AG)
        r = self.cli(*answer,actor=None,ag=AG)
        self.assertEqual((r['id'],r['state'],r['target']),(preview['id'],'queued',self.cx))
        self.assertEqual(self.packet()['reply_to'],mid)
        self.cli(*answer,actor=None,ag=AG,fail=True)
        back = self.cli('send',self.cx,'reverse',actor=None,ag=AG)
        other = self.packet()
        self.assertEqual(other['id'],back['id'])
        self.cli('reply',back['id'],'back','--reply-ref',other['reply_ref'])
        self.assertEqual(self.packet()['recipient'],self.ag)
        self.assertFalse((self.state/'routes.sqlite3').exists())
        self.assertEqual({p.name for p in self.state.iterdir()},
                         {'config.json','relations.json','ag.sock','ag.lock'})

    def test_no_store_and_no_fallback(self):
        (self.home/'guard').touch()
        self.prepare()
        sentinel=self.state/'routes.sqlite3'
        sentinel.write_bytes(b'not a database')
        mid=self.cli('send','ag:@tester','original')['id']
        original=self.packet()
        self.cli('mode','set','advanced',actor=None,ag=AG)
        self.cli('reply',mid,'ok','--reply-ref',original['reply_ref'],actor=None,ag=AG)
        self.assertEqual(self.packet()['reply_to'],mid)
        self.cli('send',self.ag,'data','--id','1'*24,fail=True)
        self.cli('receipt',mid,fail=True)
        self.cli('link','revoke',self.cx,self.ag)
        self.enable()
        self.cli('reply',mid,'again','--reply-ref',original['reply_ref'],actor=None,ag=AG,fail=True)
        self.assertEqual(sentinel.read_bytes(),b'not a database')
        for p in self.state.glob('*.json'):
            for value in (original['reply_ref'],mid,'original'):
                self.assertNotIn(value,p.read_text())

    def test_original_mode_and_mixed_peer(self):
        self.prepare()
        self.cli('send',self.ag,'test','--handoff','{"task":"probe","round":1}',fail=True)
        self.cli('send','dsh:session-'+AG,'no',fail=True)
        self.cli('receive','--from',self.cx,actor=None,ag=AG,fail=True)
        self.cli('find','dsh','x','--workspace','w',fail=True)
        self.assertFalse((self.state/'routes.sqlite3').exists())
        records = {}
        for mode in ('lite','standard','advanced'):
            self.cli('mode','set',mode)
            extra = [] if mode=='lite' else ['--handoff','{"task":"probe","round":1}']
            sent = self.cli('send',self.ag,'topic',*extra)
            self.assertEqual(sent['mode'],mode)
            packet=self.packet()
            records[mode]=packet
        self.cli('mode','clear')
        for mode in ('advanced','standard','lite'):
            packet = records[mode]
            db = self.state/'routes.sqlite3'
            original = db.read_bytes()
            extra = (['--reply-ref',packet['reply_ref']] if mode=='lite' else
                     ['--handoff','{"result":"checked"}'])
            reply=self.cli('reply',packet['id'],'reply',*extra,actor=None,ag=AG)
            ack = self.packet() if mode=='lite' else json.loads(self.observation)
            self.assertEqual((reply['mode'],ack['reply_to']),(mode,packet['id']))
            if mode=='lite':
                self.cli('receipt',packet['id'],fail=True)
                self.assertEqual(original,db.read_bytes())
                self.assertNotIn(packet['id'].encode(),original)
            else:
                rec=self.cli('receipt',packet['id'],'--reply-id',reply['id'])
                self.assertEqual((rec['mode'],rec['reply_check']['result']),(mode,'matched'))
        self.assertEqual(self.cli('mode','show',actor=None,ag=AG)['mode'],'lite')

    def test_receiver_restart_and_unknown(self):
        stop = self.prepare()
        mid = self.cli('send',self.ag,'hi')['id']
        reply = ('reply',mid,'r','--reply-ref',self.packet()['reply_ref'])
        pending = self.cli('send',self.ag,'hi','--dry-run')['id']
        stop()
        self.start()
        self.cli(*reply,actor=None,ag=AG,fail=True)
        self.cli('send',self.ag,'hi','--id',pending,fail=True)
        args = ('send',self.ag,'lose-ack')
        mid = self.cli(*args,'--dry-run')['id']
        for _ in range(2):
            self.assertEqual(self.cli(*args,'--id',mid,fail=True)['code'],'LITE_UNCERTAIN')
        self.assertEqual(self.packet()['id'],mid)
        self.assertFalse(select.select([self.proc.stdout],[],[],.1)[0])
        self.assertFalse((self.state/'routes.sqlite3').exists())


if __name__ == '__main__' and sys.argv[1:2]==['client']:
    isolated_client()
elif __name__ == '__main__' and sys.argv[1:2]==['receiver']:
    simulated_receiver(sys.argv[2])
elif __name__ == '__main__':
    unittest.main()
