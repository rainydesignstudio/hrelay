// Synthetic controller; no Desktop or provider process.
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {randomUUID,createHash} from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import {EventEmitter} from 'node:events'
import {createAdapter} from '../adapters/dsh-desktop/sessions.mjs'

function fixture(t) {
  const dir=fs.realpathSync(fs.mkdtempSync('/tmp/relay-s-'))
  const original='session-'+randomUUID(), created='session-'+randomUUID()
  const g={path:dir,workspace:'test',titles:{old:'before',extra:'second'},original,newRole:'extra',
    expires:Date.now()+120000}
  fs.writeFileSync(path.join(dir,'ds-scope.json'),JSON.stringify(g),{mode:0o600})
  const members=new Map([[original,{id:original,title:'before'}]])
  const ws={id:'existing',path:dir,title:'test',sessionIds:[original],getSessionHeaders:()=>[...members.values()]}
  const captured=[]
  const agent={id:original,status:'idle',inbox:{hasPending:false},steer:m=>captured.push(m),
    runMaintenance:async f=>f(new AbortController().signal)}
  const ctx=Object.assign(new EventEmitter(),{
    workspaceRegistry:{list:()=>[ws],archivedSessionIds:[]},
    sessions:members,sessionProjections:{snapshot:s=>({values:{title:s.title}})},
    agents:{get:id=>id===original?agent:undefined},
    sessionController:{
      async create(r) {
        assert.deepEqual(r,{workspaceId:ws.id})
        members.set(created,{id:created,title:null})
        ws.sessionIds.push(created)
        return {sessionId:created}
      },
      async rename(r) { members.get(r.sessionId).title=r.title }
    }
  })
  const ad=createAdapter(ctx,dir)
  t.after(()=>{ad.dispose();fs.rmSync(dir,{recursive:true,force:true})})
  return {dir,original,created,ws,members,ctx,captured,agent,handle:ad.handle}
}
test('only approved new role, verified membership, no reuse of existing ID',async t=>{
  const f=fixture(t)
  await assert.rejects(f.handle({op:'new',role:'old'}))
  assert.equal((await f.handle({op:'check',role:'extra'})).state,'ready')
  const newOne=await f.handle({op:'new',role:'extra'})
  assert.equal(newOne.id,f.created)
  assert.equal(newOne.state,'verified')
  assert.equal(f.members.get(f.original).title,'before')
  assert.equal((await f.handle({op:'new',role:'extra'})).state,'conflict')
  f.ctx.workspaceRegistry.archivedSessionIds.push(f.original)
  await assert.rejects(f.handle({op:'read',role:'old'}))
})
test('failed attach retains returned ID, never creates a second time',async t=>{
  const f=fixture(t)
  f.ctx.sessionController.create=async()=>{throw {data:{sessionId:f.created}}}
  assert.deepEqual(await f.handle({op:'new',role:'extra'}),{state:'created',id:f.created})
  await assert.rejects(f.handle({op:'new',role:'extra'}))
  const g=fixture(t)
  g.ctx.sessionController.create=async()=>({sessionId:g.original})
  assert.equal((await g.handle({op:'new',role:'extra'})).state,'unknown')
  assert.equal(g.members.get(g.original).title,'before')
})
test('role-specific idle wake, short step, digest, revocation and duplicate guards',async t=>{
  const f=fixture(t)
  const r={op:'turn',role:'old',step:'XY',text:'hrelay authorized test'}
  const intent={step:r.step,role:r.role,expires:Date.now()+60000,
    digest:createHash('sha256').update(r.text).digest('hex')}
  fs.writeFileSync(path.join(f.dir,'ds-intent-XY'),JSON.stringify(intent))
  f.agent.status='running'
  await assert.rejects(f.handle(r))
  f.agent.status='idle'
  await assert.rejects(f.handle({...r,text:r.text+' extra'}))
  assert.equal((await f.handle(r)).state,'accepted')
  await assert.rejects(f.handle(r))
  assert.equal(f.captured.length,1)
  assert.equal(f.captured[0].source.kind,'hrelay')
  fs.writeFileSync(path.join(f.dir,'stop'),'')
  await assert.rejects(f.handle({op:'read',role:'old'}))
})
