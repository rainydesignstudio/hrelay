// No DSH installation needed. The child CLI can only reach the temporary socket.
import assert from 'node:assert/strict'
import {spawn} from 'node:child_process'
import {EventEmitter, once} from 'node:events'
import {createHash, randomUUID} from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import {fileURLToPath} from 'node:url'
import {test} from 'node:test'
import {DatabaseSync} from 'node:sqlite'
import {apply, gateway} from '../adapters/dsh-desktop/index.mjs'

const cli=fileURLToPath(new URL('../scripts/hrelay.py',import.meta.url))
const text='probe: '+randomUUID()
const id=randomUUID().replaceAll('-','').slice(0,24)
const scope={sender:'codex:'+randomUUID(),session:'session-'+randomUUID(),title:'tester',workspace:'lab',
  path:'/project',id,digest:createHash('sha256').update(text).digest('hex'),expires:Date.now()+300000}
const target='dsh:'+scope.session
const query={op:'inspect',sender:scope.sender,target,workspace:'lab'}
const send={...query,op:'link-wake',id,text}
function fixture(t){
  const dir=fs.realpathSync(fs.mkdtempSync('/tmp/hrelay-'))
  const socket=path.join(dir,'wake.sock')
  const file=path.join(dir,'wake.json')
  fs.writeFileSync(file,JSON.stringify(scope),{mode:0o600})
  const head={id:scope.session}
  let headers=[head]
  const session={id:head.id,title:scope.title,header:head}
  const ws={path:scope.path,title:scope.workspace,getSessionHeaders:()=>headers}
  const ctx=new EventEmitter()
  const events=[]
  const agent={id:head.id,session,inbox:{hasPending:false},status:'idle',
    runMaintenance:fn=>fn(new AbortController().signal),steer:msg=>{
      events.push(msg)
      ctx.emit('agent/inbox/claimed',{agent,message:msg,turn:8})
    }}
  const registry={archivedSessionIds:[],list:()=>[ws]}
  let loads=0
  Object.assign(ctx,{workspaceRegistry:registry,agents:{get:()=>agent},
    sessions:{get:id=>id===head.id?session:{id,title:scope.title}},
    sessionProjections:{snapshot:s=>({values:{title:s.title}})},
    sessionController:{resolveAgent:async()=>{loads++;return {agent}}},
    effect(fn){ctx.dispose=fn()}})
  t.after(()=>{ctx.dispose?.();fs.rmSync(dir,{recursive:true,force:true})})
  return {ctx,agent,session,ws,head,headers,registry,events,dir,file,socket,loads:()=>loads}
}

test('reject mismatches, ambiguous titles, archived, cold and busy before activation',async t=>{
  const f=fixture(t),g=gateway(f.ctx,f.dir)
  await assert.rejects(g.handle({...send,sender:'codex:'+randomUUID()}),/OUT_OF_SCOPE/)
  await assert.rejects(g.handle({...send,target:'dsh:other'}),/OUT_OF_SCOPE/)
  await assert.rejects(g.handle({...send,workspace:'bad'}),/OUT_OF_SCOPE/)
  await assert.rejects(g.handle({...send,text:'tampered'}),/UNAPPROVED_MESSAGE/)
  f.ws.path='/wrong'
  await assert.rejects(g.handle(send),/WORKSPACE_MISMATCH/)
  f.ws.path=scope.path
  f.registry.archivedSessionIds.push(f.head.id)
  await assert.rejects(g.handle(send),/ARCHIVED/)
  f.registry.archivedSessionIds.pop()
  f.head.origin='subagent'
  await assert.rejects(g.handle(send),/NOT_ORDINARY_MEMBER/)
  delete f.head.origin
  f.headers.push({id:'other'})
  await assert.rejects(g.handle(send),/AMBIGUOUS_TITLE/)
  f.headers.pop()
  f.session.title='renamed'
  await assert.rejects(g.handle(send),/TITLE_MISMATCH/)
  f.session.title=scope.title
  f.agent.status='running'
  await assert.rejects(g.handle(send),/BUSY/)
  f.agent.status='idle'
  f.agent.inbox.hasPending=true
  await assert.rejects(g.handle(send),/BUSY/)
  f.ctx.agents.get=()=>undefined
  await assert.rejects(g.handle(send),/NOT_LOADED/)
  assert.equal(f.loads(),0)
  assert.equal(f.events.length,0)
})

test('recheck after await and guard maintenance, revocation and unload',async t=>{
  const f=fixture(t),g=gateway(f.ctx,f.dir)
  let delivery=g.handle(send);f.agent.status='running'
  await assert.rejects(delivery,/BUSY/)
  f.agent.status='idle'
  f.agent.runMaintenance=()=>{throw Error('maintenance')}
  await assert.rejects(g.handle(send),/BUSY_OR_UNAVAILABLE/)
  fs.writeFileSync(f.file,'{}')
  await assert.rejects(g.handle(send),/REVOKED/)
  fs.writeFileSync(f.file,JSON.stringify(scope))
  g.close()
  await assert.rejects(g.handle(send),/REVOKED/)
  assert.equal(f.events.length,0)
})

test('cold neighbour: compare title hints only, refuse ambiguity or missing metadata',async t=>{
  const f=fixture(t), g=gateway(f.ctx,f.dir)
  f.headers.push({id:'sibling'})
  f.ctx.sessions.get=id=>id===f.head.id?f.session:undefined
  let title
  f.ctx.sessionProjectionCache={
    cachedSnapshot:(h,keys)=>{
      assert.equal(h.id,'sibling')
      assert.deepEqual([...keys],['title'])
    },
    cachedPredecessorTitle:()=>({values:{title}})
  }
  await assert.rejects(g.handle(query),/COLD_TITLE_UNAVAILABLE/)
  title=scope.title
  await assert.rejects(g.handle(query),/AMBIGUOUS_TITLE/)
  title='unrelated'
  assert.equal((await g.handle(query)).state,'idle')
  assert.equal(f.loads(),0)
  assert.equal(f.events.length,0)
})

test('reject duplicate workspaces, expired permissions, and archive during lookup',async t=>{
  const f=fixture(t),g=gateway(f.ctx,f.dir)
  f.registry.list=()=>[f.ws,f.ws]
  await assert.rejects(g.handle(query),/WORKSPACE_MISMATCH/)
  f.registry.list=()=>[f.ws]
  const delivery=g.handle(send)
  f.registry.archivedSessionIds.push(f.head.id)
  await assert.rejects(delivery,/ARCHIVED/)
  fs.writeFileSync(f.file,JSON.stringify({...scope,expires:Date.now()-1}))
  assert.throws(()=>gateway(f.ctx,f.dir),/INVALID_SCOPE/)
  assert.equal(f.events.length,0)
})

function pending(f) {
  const file=path.join(f.dir,'routes.sqlite3')
  const db=new DatabaseSync(file)
  fs.chmodSync(file,0o600)
  db.exec(`CREATE TABLE links(a,b,state,generation,revision);
           CREATE TABLE messages(mid,src,dst,parent,state);
           CREATE TABLE link_messages(mid,generation,revision,alias,claimed);
           CREATE TABLE message_modes(mid,mode); CREATE TABLE aliases(host,key,uid)`)
  db.prepare("INSERT INTO links VALUES(?,?,'enabled','g','v')").run(scope.sender,target)
  db.prepare("INSERT INTO message_modes VALUES(?,'advanced')").run(id)
  db.prepare("INSERT INTO messages VALUES(?,?,?,NULL,'pending')").run(id,scope.sender,target)
  db.prepare("INSERT INTO link_messages VALUES(?,'g','v',NULL,0)").run(id)
  db.close()
}
test('Link disabled during resolve prevents wake',async t=>{
  const f=fixture(t),g=gateway(f.ctx,f.dir)
  pending(f)
  const result=g.handle(send)
  const db=new DatabaseSync(path.join(f.dir,'routes.sqlite3'))
  db.exec("UPDATE links SET state='paused'")
  db.close()
  await assert.rejects(result,/LINK_UNAVAILABLE/)
  assert.equal(f.events.length,0)
})

test('only one attempt, also across reload and ambiguous outcome',async t=>{
  const f=fixture(t),g=gateway(f.ctx,f.dir)
  pending(f)
  const res=await Promise.allSettled([g.handle(send),g.handle(send)])
  assert.equal(res.filter(r=>r.status==='fulfilled').length,1)
  assert.equal(f.events.length,1)
  await assert.rejects(gateway(f.ctx,f.dir).handle(send),/ALREADY_USED/)
  const f2=fixture(t),g2=gateway(f2.ctx,f2.dir)
  pending(f2)
  f2.agent.steer=()=>{throw Error('unknown')}
  await assert.rejects(g2.handle(send),/UNKNOWN/)
  await assert.rejects(g2.handle(send),/ALREADY_USED/)
})

test('CLI / plugin socket through scoped discovery, preview, delivery, receipt, reply preview and disposal',async t=>{
  const f=fixture(t)
  apply(f.ctx,{directory:f.dir})
  const run=async (args,receiver=false,success=true,dir=f.dir)=>{
    const env={HOME:f.dir,PATH:'/opt/homebrew/bin:/usr/bin:/bin'}
    if(receiver)env.DSH_SESSION_ID=scope.session
    else env.CODEX_THREAD_ID=scope.sender.slice(6)
    const p=spawn(process.env.PYTHON||'python3',['-IB',cli,'--state-dir',dir,...args],{env})
    let result=''
    p.stdout.on('data',b=>result+=b)
    p.stderr.on('data',b=>result+=b)
    const [exit]=await once(p,'close')
    assert.equal(exit===0,success,result)
    return JSON.parse(result)
  }
  const normal=path.join(f.dir,'.local/share/harness-relay')
  fs.mkdirSync(normal,{recursive:true,mode:0o700})
  const cfg=path.join(normal,'config.json')
  fs.writeFileSync(cfg,JSON.stringify({schema:1,default:'standard',sessions:{}}),{mode:0o600})
  await run(['find','dsh','tester','--workspace','lab'],false,false)
  fs.writeFileSync(cfg,JSON.stringify({schema:1,default:'advanced',sessions:{}}))
  const found=await run(['find','dsh','tester','--workspace','lab'])
  assert.equal(found[0].target,target)
  const command=['send',target,text,'--wake-if-idle','--workspace','lab','--id',id]
  assert.match((await run(command,false,false,normal)).error,/separate/)
  assert(!fs.existsSync(path.join(normal,'routes.sqlite3')))
  assert.match((await run(['send',target,text,'--workspace','lab'],false,false)).error,/requires/)
  assert.match((await run(['send',target,text,'--wake-if-idle'],false,false)).error,/workspace/)
  assert.match((await run([...command,'--id','f'.repeat(24)],false,false)).error,/outside scope/)
  assert.match((await run(['send',target,'other',...command.slice(3),'--dry-run'],false,false)).error,/outside scope/)
  assert.match((await run(['send','dsh:@absent',...command.slice(2),'--dry-run'],false,false)).error,/unregistered/)
  assert.equal((await run([...command,'--dry-run'],false,false)).code,'LINK_REQUIRED')
  const enable=['link','enable',scope.sender,target]
  const preview=await run(enable)
  await run([...enable,'--confirm',preview.confirm])
  assert.equal((await run([...command,'--dry-run'])).state,'dry-run')
  assert.equal(f.events.length,0)
  await run(['register','tester'],true)
  const alias=['send','dsh:@tester',...command.slice(2),'--dry-run']
  assert.equal((await run(alias)).target,target)
  const receipt=await run(command)
  assert.equal(receipt.state,'accepted')
  assert.equal(receipt.message_id,f.events[0].id)
  assert.equal(f.events[0].source.kind,'hrelay')
  assert.equal(f.events[0].source.form,'relay')
  assert.equal(f.events[0].source.sender,scope.sender)
  assert.equal(JSON.parse(f.events[0].content[0].text.split('\n')[1]).text,text)
  assert.equal((await run(['receipt',id])).target,target)
  const reply=await run(['reply',id,'echo','--dry-run'],true)
  assert.equal(reply.reply_to,id)
  assert.equal(reply.target,scope.sender)
  assert.match((await run(command,false,false)).error,/ALREADY_USED|duplicate/)
  assert(!fs.readFileSync(path.join(f.dir,'routes.sqlite3')).includes(text))
  assert(!fs.readFileSync(path.join(f.dir,'events.jsonl')).includes(text))
  f.ctx.dispose();f.ctx.dispose=null
  assert(!fs.existsSync(f.socket))
  assert.match((await run(command,false,false)).error,/unavailable/)
  assert.equal(f.events.length,1)
})
