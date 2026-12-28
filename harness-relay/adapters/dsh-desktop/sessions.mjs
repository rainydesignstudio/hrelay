// Optional, short-lived scoped adapter. Ordinary sends never call this entrypoint.
import fs from 'node:fs'
import net from 'node:net'
import path from 'node:path'
import {randomUUID,createHash} from 'node:crypto'

export const name='hrelay-session-test'
export const inject=['agents','sessions','sessionController','workspaceRegistry','sessionProjections','sessionProjectionCache']
const valid=/^session-[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/
function check(x){if(!x)throw Error('unavailable')}

export function createAdapter(ctx,dir){
  const owner=fs.lstatSync(dir)
  check(owner.isDirectory() && owner.uid===process.getuid() && !(owner.mode&0o077) && fs.realpathSync(dir)===dir)
  const file=path.join(dir,'ds-scope.json')
  const st=fs.lstatSync(file)
  check(st.isFile() && st.uid===owner.uid && !(st.mode&0o077) && st.size<8192)
  const read=()=>fs.readFileSync(file,'utf8')
  const raw=read(), g=JSON.parse(raw)
  check(/^[A-Za-z0-9_-]+$/.test(g.newRole) && valid.test(g.original) &&
    Number.isSafeInteger(g.expires) && fs.realpathSync(g.path)===g.path)
  const cleanups=new Map(), accepted=new Map()
  let open=true
  function workspace(){
    check(open && read()===raw && Date.now()<g.expires && !fs.existsSync(path.join(dir,'stop')))
    const choices=ctx.workspaceRegistry.list().filter(w=>w.title===g.workspace && w.path===g.path)
    check(choices.length===1 && fs.realpathSync(g.path)===g.path)
    return choices[0]
  }
  const keys=new Set(['title'])
  function match(title){
    const m=[]
    for(const h of workspace().getSessionHeaders()){
      if(h.origin!==undefined || ctx.workspaceRegistry.archivedSessionIds.includes(h.id))continue
      const sess=ctx.sessions.get(h.id), cache=ctx.sessionProjectionCache
      const proj=sess ? ctx.sessionProjections.snapshot(sess,keys)
        : cache.cachedSnapshot(h,keys) ?? cache.cachedPredecessorTitle(h)
      const t=proj?.values?.title
      check(t===null||typeof t==='string')
      if(t===title)m.push(h.id)
    }
    return m
  }
  function verify(role,id){
    const label=g.titles[role]
    check(typeof label==='string' && valid.test(id))
    const found=match(label)
    check(found.length===1 && found[0]===id && !ctx.workspaceRegistry.archivedSessionIds.includes(id))
    return ctx.agents.get(id)
  }
  function record(kind,role,extra={}){
    fs.appendFileSync(path.join(dir,'ds-events'),JSON.stringify({kind,role,at:Date.now(),...extra})+'\n',{mode:0o600})
  }
  ctx.on('agent/inbox/claimed',({agent,message,turn})=>{
    const expected=accepted.get(message.id)
    if(expected && agent.id===expected.id)record('claimed',expected.role,{step:expected.step,turn,source:message.source.kind})
  })
  function install(agent,role){
    if(cleanups.has(agent.id))return
    const dispose=agent.ctx.tools.register({
      name:'hrelay_probe',description:'Use the exact step code only for an authorized hrelay test.',
      parameters:{type:'object',additionalProperties:false,properties:{code:{type:'string'}},required:['code']},
      output:{schema:{type:'string'},render:(_,value)=>[{type:'text',text:value}]},
      async execute(args,exec){
        check(exec.agent===agent && exec.callId && !exec.signal.aborted &&
          verify(role,agent.id)===agent && /^[A-Z0-9-]{4,56}$/.test(args.code))
        record('probe',role,{code:args.code})
        return await new Promise((resolve,reject)=>{
          const s=net.createConnection(path.join(dir,'input-dsh'))
          let data=''
          s.setTimeout(45000,()=>s.destroy(Error('timeout')))
          s.on('error',reject)
          s.on('connect',()=>s.write(JSON.stringify({id:agent.id,call:exec.callId,code:args.code})+'\n'))
          s.on('data',b=>{data+=b;if(data.includes('\n')){s.destroy();resolve(data.trim())}})
          s.on('end',()=>reject(Error('closed')))
        })
      }
    })
    cleanups.set(agent.id,dispose)
  }
  async function handle(r){
    const ws=workspace(),title=g.titles[r.role]
    check(Object.hasOwn(g.titles,r.role) && typeof title==='string')
    const found=match(title)
    if(r.op==='check'||r.op==='new'){
      check(r.role===g.newRole)
      if(found.length)return {state:'conflict'}
      if(r.op==='check')return {state:'ready'}
      const before=new Set(ws.sessionIds)
      fs.writeFileSync(path.join(dir,'ds-new-slot'),'reserved',{flag:'wx',mode:0o600})
      let id
      try{
        id=(await ctx.sessionController.create({workspaceId:ws.id})).sessionId
        if(before.has(id)||id===g.original)return {state:'unknown'}
        check(valid.test(id) && workspace().sessionIds.includes(id))
        await ctx.sessionController.rename({sessionId:id,title})
        verify(r.role,id)
        return {state:'verified',title,workspace:g.workspace,id}
      }catch(e){
        id??=e?.data?.sessionId
        return valid.test(id)&&!before.has(id)&&id!==g.original?{state:'created',id}:{state:'unknown'}
      }
    }
    const id=r.role===g.newRole?fs.readFileSync(path.join(dir,'id-'+r.role),'utf8'):g.original
    const a=verify(r.role,id)
    if(r.op==='read')return {id,title,workspace:true,status:a?.status??'unloaded',pending:a?.inbox?.hasPending}
    check(a && a.status==='idle' && a.inbox?.hasPending===false)
    if(r.op==='mount'){
      install(a,r.role)
      return {mounted:true}
    }
    check(r.op==='turn' && typeof r.text==='string' && r.text.includes('hrelay') &&
       r.text.length<1800 && /^[A-Z0-9-]{2,56}$/.test(r.step))
    const grantFile=path.join(dir,'ds-intent-'+r.step)
    function authorized(){
      const intent=JSON.parse(fs.readFileSync(grantFile,'utf8'))
      check(intent.step===r.step && intent.digest===createHash('sha256').update(r.text).digest('hex') &&
        intent.role===r.role && Date.now()<intent.expires)
    }
    authorized()
    const msg={id:randomUUID(),role:'user',source:{kind:'hrelay',form:'relay',relayId:r.step},
      content:[{type:'text',text:r.text}]}
    await a.runMaintenance(async signal=>{
      check(!signal.aborted && verify(r.role,id)===a && a.inbox?.hasPending===false)
      authorized()
      fs.writeFileSync(path.join(dir,'ds-used-'+r.step),'attempt',{flag:'wx',mode:0o600})
      accepted.set(msg.id,{id,role:r.role,step:r.step})
      a.steer(msg)
    })
    return {state:'accepted'}
  }
  return {handle,dispose(){
    open=false
    for(const cleanup of cleanups.values())cleanup()
    cleanups.clear()
  }}
}

export function apply(ctx,config){
  ctx.effect(()=>{
    const dir=config.directory, sock=path.join(dir,'ds.sock')
    check(!fs.existsSync(sock) && Buffer.byteLength(sock)<104)
    const adapter=createAdapter(ctx,dir), clients=new Set()
    const server=net.createServer(c=>{
      clients.add(c);c.once('close',()=>clients.delete(c));c.on('error',()=>c.destroy())
      c.setTimeout(20000,()=>c.destroy())
      let buf=''
      c.setEncoding('utf8')
      c.on('data',function ingest(chunk){
        buf+=chunk
        if(buf.length>8192)return c.destroy()
        if(!buf.includes('\n'))return
        c.off('data',ingest)
        Promise.resolve().then(()=>adapter.handle(JSON.parse(buf))).catch(()=>({error:'DSH_REFUSED_OR_UNKNOWN'}))
          .then(out=>c.end(JSON.stringify(out)+'\n'))
      })
    })
    server.on('error',()=>adapter.dispose())
    server.listen(sock,()=>fs.chmodSync(sock,0o600))
    return ()=>{adapter.dispose();for(const c of clients)c.destroy();if(server.listening)server.close()}
  })
}
