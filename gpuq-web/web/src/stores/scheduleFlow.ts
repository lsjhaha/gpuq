import {uiText, localeTag} from '@/stores/i18n'
// The recorder captures the instant before dispatch. Only "running" is a receipt.
export type State='unverified'|'running'|'wait'|'reserve'|'place'|'backfill'
export interface Task {
  id:number; name:string; server:string; gpus:number[]; count?:number; action:State
  candidates?:string[]; reason?:string; eta_s:number|null; deadline_s?:number|null
  wait_s?:number; duration_s?:number|null; confidence?:string; best_fit?:[string,number[]]|null
}
export interface Host {
  status?:'online'|'offline'|'stale'|'disabled'; last_seen?:string|null
  server:string; indices:number[]; available:number[]; models:string[]; in15:number; in60:number
}
export interface Frame {
  fallback_reason?:string; candidate_count?:number; solver_candidates?:number; paused_count?:number
  baseline?:{groups4:number;gpus:number}; proposal?:{groups4:number;gpus:number}
  at:string; mode:string; trigger:string; engine:string; elapsed_ms:number; queued:number
  hosts:Host[]; jobs:Task[]; running:Task[]; caption?:string; focus?:number
}
export const labels:Record<State,string>={unverified:'待核实',running:'运行中',wait:'等待',reserve:'预留',place:'拟分配',backfill:'回填'}
const reasons:Record<string,string>={split:'空闲卡分散，单机不足',reservation_limit:'同一时间段并发额度已预留',window:'等待进入规划窗口',scheduled:'尚未到启动时间',limit:'并发额度已满',preparing:'等待环境就绪',scope:'没有匹配的在线服务器',capacity:'等待可用卡组'}
export function duration(s?:number|null){
  if(s==null)return uiText('未知')
  if(!s)return uiText('本轮')
  if(s<60)return s+uiText(' 秒')
  if(s>=3600)return Math.floor(s/3600)+uiText(' 小时 ')+Math.floor(s%3600/60)+uiText(' 分')
  return Math.ceil(s/60)+uiText(' 分钟')
}
export function explain(j:Task){
  if(j.action==='unverified')return uiText('上次确认运行，当前无法核实进程。卡号为原分配记录。')
  if(j.action==='running'){
    const source:Record<string,string>={progress:uiText('根据当前进度估计'),history:uiText('根据历史耗时估计'),low:uiText('历史样本较少'),bound:uiText('按声明上限估计')}
    return j.eta_s!=null?uiText('预计剩余 ')+duration(j.eta_s)+' · '+(source[j.confidence||'']||uiText('预计释放')):uiText('暂无可靠的结束时间')
  }
  if(j.action==='wait')return (uiText(reasons[j.reason||''])||uiText('排队中'))+(j.eta_s?uiText(' · 预计 ')+duration(j.eta_s)+uiText(' 后可启动'):'')
  if(j.action==='reserve')return uiText('保留同机 ')+j.count+uiText(' 张卡')+(j.eta_s?uiText(' · 预计 ')+duration(j.eta_s)+uiText(' 后可启动'):uiText(' · 等待卡组就绪'))
  if(j.action==='backfill')return uiText('回填上限 ')+duration(j.duration_s)+uiText(' · 距预留 ')+duration(j.deadline_s)
  const other=j.best_fit?.[0]
  return (other&&other!==j.server?uiText('最佳适应会选择 ')+other+' · ':'')+uiText('计划本轮分配，启动前复核')
}
export function fallbackReason(code:string){
  const reason:Record<string,string>={warming_up:uiText('求解器启动中'),no_solution:uiText('限时内未取得解'),timeout:uiText('求解超时'),
    candidate_limit:uiText('候选超过上限'),worker_failure:uiText('求解器通信失败'),solver_unavailable:uiText('求解器不可用'),
    incumbent_better:uiText('已有方案评分更高'),invalid_solution:uiText('结果未通过复核')}
  return reason[code]||code
}
export function decision(f:Frame){
  const parts=[f.mode==='shadow'?uiText('影子对比'):f.trigger==='handoff'?uiText('快速接卡'):uiText('周期规划')]
  if(f.engine==='idle')parts.push(f.queued?uiText('暂无就绪作业'):uiText('无排队作业'))
  else parts.push((f.engine==='CP-SAT'?'CP-SAT':f.candidate_count===0?uiText('本轮无可用卡组'):uiText('最佳适配'))+' · '+f.elapsed_ms+' ms')
  if(f.fallback_reason)parts.push(fallbackReason(f.fallback_reason))
  if(f.candidate_count&&f.solver_candidates&&f.candidate_count>f.solver_candidates)
    parts.push(uiText('候选 ')+f.candidate_count.toLocaleString()+' → '+f.solver_candidates.toLocaleString())
  if(f.proposal&&f.baseline&&f.proposal.groups4!==f.baseline.groups4)
    parts.push(uiText('剩余四卡组 ')+f.proposal.groups4+uiText('，原策略 ')+f.baseline.groups4)
  return parts.join(' · ')
}
export const unavailable=(h:Host)=>!!h.status&&h.status!=='online'
export const statusText=(h:Host)=>h.status==='offline'?uiText('离线'):h.status==='stale'?uiText('采样延迟'):h.status==='disabled'?uiText('停调'):uiText('在线')
export const lastSeen=(h:Host)=>h.last_seen?uiText('上次在线 ')+new Date(h.last_seen).toLocaleString(localeTag.value,{hour12:false}):''
export const model=(h:Host)=>h.models.map(s=>s.replace(/^NVIDIA /,'').replace(/-SXM.*/,'')).join(' / ')
export const frameTime=(at:string)=>new Date(at).toLocaleTimeString(localeTag.value,{hour12:false})
export function slot(h:Host,i:number,f:Frame,selected?:Task){
  const uses=(j:Task)=>j.server===h.server&&j.gpus.includes(i)
  const pending=f.jobs.filter(j=>j.action!=='wait'&&uses(j))
  const occupant=f.running.find(uses)
  const assignment=pending.find(j=>j.action!=='reserve')
  const reserved=pending.find(j=>j.action==='reserve')
  const state=occupant?.action||assignment?.action||(reserved?'reserve':h.available.includes(i)?'free':'other')
  const title=[occupant,assignment,reserved].filter(Boolean).map(j=>uiText(labels[j!.action])+' #'+j!.id)
  return {i,state,reserved:!!reserved,marked:selected&&uses(selected)&&selected.action!=='wait',
    title:h.server+' · GPU '+i+' · '+(unavailable(h)?statusText(h)+' · ':'')+(title.join(' / ')||(state==='free'?uiText('空闲'):uiText('其他占用或暂不可用')))}
}

// A local, deterministic walkthrough. No API writes or real job URLs.
export function walkthrough():Frame[]{
  const sequence=[
    uiText('A 还剩 4 张卡，B 还剩 2 张。新训练需要 2 张卡，5 分钟后另有一项 4 卡训练。'),
    uiText('把 2 卡训练放到 B，A 上的 4 张卡能一起留给下一项训练。'),
    uiText('评测由外部保证 2 分钟内结束，能在预留前跑完。允许它临时使用 A 的两张卡。'),
    uiText('评测正在运行。A 上的预留仍然有效，长任务继续等待。'),
    uiText('评测结束，4 张卡已归还。等待约定的启动时间。'),
    uiText('4 卡训练按计划启动。另一项 2 卡训练仍在 B 上运行。')
  ]
  const ids=(n:number)=>Array.from({length:n},(_,i)=>i)
  function running(id:number,name:string,server:string,gpus:number[],eta_s:number):Task{
    return {id,name,server,gpus,eta_s,action:'running',confidence:'progress'}
  }
  return sequence.map((caption,n)=>{
    const seconds=[0,2,10,20,130,300][n]
    const runningJobs=[
      running(101,uiText('ViT · 预训练'),'A',[0,1,2,3],5400-seconds),
      running(102,uiText('SegFormer · 微调'),'B',[0,1,2,3],7200-seconds),
      running(103,uiText('ResNet · 消融'),'B',[4,5],2400-seconds),
      running(104,uiText('Embedding · 索引'),'C',ids(4),5100-seconds)]
    const jobs:Task[]=[]
    if(n<2)jobs.push({id:105,name:uiText('Swin · 2 卡训练'),count:2,action:n?'place':'wait',server:n?'B':'',gpus:n?[6,7]:[],eta_s:n?0:null,candidates:['A','B']})
    else runningJobs.unshift(running(105,uiText('Swin · 2 卡训练'),'B',[6,7],4000-seconds))
    if(n<5)jobs.push({id:106,name:uiText('MAE · 4 卡训练'),count:4,action:n?'reserve':'wait',reason:'scheduled',server:n?'A':'',gpus:n?[4,5,6,7]:[],eta_s:300-seconds,candidates:['A','B']})
    else runningJobs.unshift(running(106,uiText('MAE · 4 卡训练'),'A',[4,5,6,7],8100))
    if(n===2)jobs.unshift({id:107,name:uiText('Probe · 短评测'),count:2,action:'backfill',server:'A',gpus:[4,5],eta_s:0,duration_s:120,deadline_s:290,candidates:['A']})
    if(n===3)runningJobs.unshift(running(107,uiText('Probe · 短评测'),'A',[4,5],110))
    const hosts=['A','B','C'].map(server=>{
      const indices=ids(server==='C'?4:8)
      return {server,indices,available:indices.filter(i=>!runningJobs.some(j=>j.server===server&&j.gpus.includes(i))),
              models:[server==='C'?'A100':'A40'],in15:0,in60:server==='B'?2:0}
    })
    return {hosts,jobs,running:runningJobs,queued:jobs.length,mode:'demo',engine:'CP-SAT',elapsed_ms:0,trigger:'tick',
            at:new Date(2026,0,1,10,0,seconds).toISOString(),focus:[105,105,107,107,106,106][n],caption}
  })
}

// Expand the same six decisions with unrelated background workloads.
export function fleetDemo():Frame[]{
  const hosts:Host[]=Array.from({length:97},(_,k)=>{
    const indices=Array.from({length:8},(_,i)=>i)
    const free=k<93?k%5:8
    return {server:'gpu-'+String(k+4).padStart(3,'0'),indices,available:indices.slice(8-free),
      in15:free,in60:free,models:[k%2?'A100':'A40']}
  })
  const running:Task[]=hosts.slice(0,93).map((h,k)=>({
    id:108+k,server:h.server,gpus:h.indices.slice(0,8-h.available.length),action:'running',
    name:[uiText('ViT · 微调'),uiText('Swin · 预训练'),uiText('CLIP · 评测'),uiText('MAE · 消融')][k%4]+' / '+(k+1),
    eta_s:null
  }))
  return walkthrough().map(f=>({...f,running:f.running.concat(running),hosts:f.hosts.concat(hosts)}))
}
