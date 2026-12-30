<template>
  <div class="ops">
    <header class="top">
      <div><h1>{{recovery?uiText('恢复中心'):uiText('资源分析')}}</h1>
        <p>{{recovery?uiText('最近 14 天的失败、失联与启动待确认记录'):uiText('按启动记录统计等待，按占卡时长统计用量 · 北京时间')}}</p>
      </div>
      <div class="controls">
        <template v-if="!recovery"><button v-for="d in [1,7,30]" :key="d" :aria-pressed="days===d" @click="days=d;load()">{{d===1?uiText('24 小时'):d+uiText(' 天')}}</button></template>
        <button @click="load()" :disabled="busy">{{busy?uiText('读取中…'):uiText('刷新')}}</button>
      </div>
    </header>
    <p role="alert" v-if="error">{{error}}</p>
    <template v-if="report && !recovery">
      <div class="kpis">
        <div v-for="[name,value,hint] in cards" :key="name">
          <small>{{name}}</small><strong>{{value}}</strong><small>{{hint}}</small>
        </div>
      </div>
      <section>
        <div class="top"><h2>{{ uiText('集群热力图') }}</h2><div class="controls">
          <button v-for="m in metrics" :key="m.id" :aria-pressed="metric===m.id" @click="metric=m.id">{{uiText(m.name)}}</button>
        </div></div>
        <div class="scroll" v-if="servers.length">
          <table class="heat"><thead><tr><th>{{ uiText('服务器') }}</th><th v-for="t in times" :key="t">{{axis(t)}}</th><th>{{ uiText('均值') }}</th></tr></thead>
            <tbody><tr v-for="s in servers" :key="s"><td>{{s}}</td>
              <td v-for="t in times" :key="t"><button :class="{gap:!sample(s,t)}" :style="tile(sample(s,t))" :title="tip(s,t)" :aria-label="tip(s,t)" @mouseenter="focus=tip(s,t)" @focus="focus=tip(s,t)" @click="focus=tip(s,t)">{{percent(sample(s,t))}}</button></td>
              <td>{{percent(average(s))}}%</td></tr></tbody>
          </table>
        </div>
        <p v-else>{{ uiText('正在等待首批在线样本。图中仅展示升级后采集的数据。') }}</p>
        <p>{{focus||uiText('每分钟采样，数值为百分比。选中格子查看明细。缺失样本以横线标记。')}}</p>
        <p v-if="report.delayed||report.dropped">{{ uiText('采样记录有缺口 · 跳过') }} {{report.dropped}} {{ uiText('帧') }}</p>
      </section>
      <div class="panes">
        <section><h2>{{ uiText('排队时间') }}</h2>
          <table><thead><tr><th>{{ uiText('申请') }}</th><th>{{ uiText('已启动') }}</th><th>{{ uiText('中位数') }}</th><th>P95</th><th>≥1h</th></tr></thead>
            <tbody><tr v-for="w in report.waits" :key="w.key"><td>{{systemMessage(w.key)}}</td><td>{{w.count}}</td><td>{{duration(w.median)}}</td><td>{{duration(w.p95)}}</td><td>{{w.long}}</td></tr></tbody>
          </table>
          <p>{{ uiText('排除定时和启动保护期，未启动任务不计入。') }}</p>
          <div class="chips"><span v-for="(v,k) in report.scope" :key="k">{{uiText(String(k))}} · {{v.count}}</span></div>
        </section>
        <section><h2>{{ uiText('调度记录') }}</h2>
          <div class="row" v-for="(v,k) in report.engines" :key="k"><span>{{String(k)==='idle'?uiText('无就绪作业'):k}}</span><b>{{v}} {{ unit('轮',v) }}</b></div>
          <div class="row"><span>{{ uiText('首次预留后原机启动 / 换机 / 等待') }}</span><b>{{report.reservations.matched||0}} / {{report.reservations.moved||0}} / {{report.reservations.waiting||0}}</b></div>
          <div class="row"><span>{{ uiText('卡位分散的轮次') }}</span><b>{{report.split}}</b></div>
          <div class="row"><span>{{ uiText('已启动回填 / 快速接卡') }}</span><b>{{report.actual.backfill||0}} / {{report.actual.handoff||0}}</b></div>
          <div class="row"><span>{{ uiText('相对贪心方案的拟分配差额') }}</span><b>{{report.delta>0?'+':''}}{{report.delta}} {{ uiText('卡次') }}</b></div>
          <p v-for="(v,k) in report.fallback" :key="k">{{ uiText('回退 ·') }} {{fallbackReason(String(k))}} · {{v}} {{ unit('轮',v) }}</p>
          <p>{{ uiText('策略按整点累计，差额可重复计入同一作业。回填和交接按实际启动回执统计，均从升级后记录。') }}</p>
        </section>
      </div>
      <section><div class="top"><h2>{{ uiText('用量明细') }}</h2><div class="controls">
        <input type="search" v-model.trim="term" :placeholder="uiText('搜索用量明细')" :aria-label="uiText('搜索用量明细')"/>
        <button v-for="(label,key) in dimensions" :key="key" :aria-pressed="dimension===key" @click="dimension=key">{{uiText(label)}}</button>
      </div></div>
        <div class="scroll"><table class="breakdown"><thead><tr><th>{{uiText(dimensions[dimension])}}</th><th>{{ uiText('占卡时长') }}</th><th>{{ uiText('GPU 小时') }}</th><th>{{ uiText('期间运行过') }}</th><th>{{ uiText('失败或失联') }}</th></tr></thead>
          <tbody><tr v-for="g in visible.slice(0,rowCount)" :key="g.project"><td>{{g.project==='未标记'||g.project==='未关联实验'?uiText(g.project):g.project}}</td>
            <td><div class="bar"><i :style="{width:(100*g.hours/Math.max(.001,visible[0].hours))+'%'}"/></div></td>
            <td>{{g.hours.toFixed(1)}}</td><td>{{g.jobs}}</td><td>{{g.failed}}</td></tr></tbody>
        </table></div>
        <div class="top"><p>{{ uiText('已显示') }} {{Math.min(visible.length,rowCount)}} / {{visible.length}} {{ uiText('记录条目') }}</p>
          <button v-if="rowCount<visible.length" @click="rowCount+=40">{{ uiText('再显示 40 项') }}</button>
        </div>
        <p>{{dimension==='agents'?uiText('按作业的 agent: 标签归组。'):dimension==='experiments'?uiText('按当前关联的实验归组。'):uiText('按队列归组。')}}{{ uiText('按实际分配卡数乘以窗口内运行时长计算。共享卡位的作业分别计时。') }}</p>
      </section>
    </template>
    <template v-else-if="report">
      <div class="kpis recovery-kpis">
        <div><small>{{ uiText('未在线服务器') }}</small><strong>{{report.offline.length}}</strong><router-link to="/servers">{{ uiText('管理服务器 ↗') }}</router-link></div>
        <div><small>{{ uiText('待恢复实验批次') }}</small><strong>{{held.length}}</strong><small>{{ uiText('仅统计已启用失败保护的实验') }}</small></div>
        <div><small>{{ uiText('待核查记录') }}</small><strong>{{report.items.length}}</strong><small>{{ uiText('最多显示最近 500 项') }}</small></div>
      </div>
      <section v-if="held.length"><h2>{{ uiText('批量失败保护') }}</h2>
        <div v-for="r in held" :key="r.id" class="row"><div>{{r.project}} / {{r.experiment}}<p>#{{r.id}} · {{systemMessage(r.reason)}}</p></div><button @click="resume(r.id)">{{ uiText('恢复后续分支') }}</button></div>
      </section>
      <section v-if="report.offline.length"><h2>{{ uiText('等待重连') }}</h2>
        <div v-for="s in report.offline" :key="s.name" class="row"><b>{{s.name}}</b><span>{{ uiText('最后在线') }}　{{when(s.last_seen)}}</span></div>
        <p>{{ uiText('重连后由调度器核对会话与退出回执，请先核实进程再考虑重试。') }}</p>
      </section>
      <section>
        <div class="top"><h2>{{ uiText('故障记录') }}</h2><input type="search" :placeholder="uiText('搜索作业、编号或服务器')" :aria-label="uiText('搜索故障')" v-model.trim="search"/></div>
        <div class="controls tags">
          <button @click="category='';pathFilter=''" :aria-pressed="!category&&!pathFilter">{{ uiText('全部') }}</button>
          <button v-for="(v,k) in report.incidents" :key="k" :aria-pressed="category===String(k)" @click="category=String(k);pathFilter=''">{{uiText(String(k))}} · {{v}}</button>
        </div>
        <div v-if="report.clusters?.length" class="controls tags">
          <span>{{ uiText('同路径故障') }}</span>
          <button v-for="c in report.clusters" :key="c.path" :aria-pressed="pathFilter===c.path" @click="pathFilter=pathFilter===c.path?'':c.path;category=''">{{c.path}} · {{c.count}}</button>
        </div>
        <div v-for="j in matches.slice(0,limit)" :key="j.id" class="incident">
          <div class="top"><router-link :to="'/jobs/'+j.id">#{{j.id}}　{{j.name}} ↗</router-link>
            <button @click="inspectJob(j.id)" :disabled="checking[j.id]">{{checking[j.id]?uiText('核查中…'):uiText('核查会话与检查点')}}</button></div>
          <p><b>{{uiText(inspections[j.id]?.category||j.category)}}</b> · {{j.server||uiText('尚未分配')}} · {{when(j.at)}} · {{uiText(j.status)}} {{ uiText('· 退出码') }} {{j.exit_code??'—'}} · {{j.leases}} {{ unit('个租约',j.leases) }}</p>
          <code v-if="inspections[j.id]?.error||j.error">{{inspections[j.id]?.error||j.error}}</code>
          <p>{{uiText(inspections[j.id]?.advice||j.advice)}}</p>
          <p class="evidence" v-if="inspections[j.id]">{{inspections[j.id].summary}}</p>
        </div>
        <button v-if="matches.length>limit" @click="limit+=40">{{ uiText('再显示 40 项') }}</button>
        <p v-if="!matches.length">{{ uiText('暂无匹配的故障记录。') }}</p>
      </section>
    </template>
  </div>
</template>
<script setup lang="ts">
import {unit,uiText, systemMessage, localeTag} from '@/stores/i18n'
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue'
import {useRoute} from 'vue-router'
import {ElMessageBox} from 'element-plus'
import axios from 'axios'
import {fallbackReason} from '@/stores/scheduleFlow'
const dimensions={projects:'项目 / 队列',experiments:'实验',agents:'Agent'}
const dimension=ref<keyof typeof dimensions>('projects')
const recovery=useRoute().path==='/recovery',days=ref(7),report=ref<any>(),busy=ref(false),error=ref(''),held=ref<any[]>([])
const metric=ref('util'),focus=ref(''),category=ref(''),search=ref(''),limit=ref(40)
const checking=ref<Record<number,boolean>>({}),inspections=ref<Record<number,any>>({})
const metrics=[{id:'util',name:'计算利用率'},{id:'owned',name:'GPUQ 占用'},{id:'external',name:'外部占用'},{id:'idle',name:'空闲'}]
const when=(s:string)=>s?new Date(s).toLocaleString(localeTag.value,{hour12:false}):uiText('未知')
const duration=(s:number)=>s>=3600?(s/3600).toFixed(1)+'h':s>=60?(s/60).toFixed(1)+'m':Math.round(s)+'s'
const term=ref(''),rowCount=ref(40)
const visible=computed(()=>report.value[dimension.value].filter((g:any)=>g.project.toLowerCase().includes(term.value.toLowerCase())))
watch(dimension,()=>{term.value='';rowCount.value=40})
watch(localeTag,()=>{focus.value=''})
watch(term,()=>rowCount.value=40)
const pathFilter=ref('')
const matches=computed(()=>report.value.items.filter((j:any)=>(!pathFilter.value||j.fault_path===pathFilter.value)&&(!category.value||category.value===j.category)&&
  ('#'+j.id+' '+j.name+' '+j.server).toLowerCase().includes(search.value.toLowerCase())))
watch([search,category,pathFilter],()=>limit.value=40)
const servers=computed(()=>[...new Set<string>(report.value.samples.map((r:any)=>r.server))].sort())
const times=computed(()=>[...new Set<number>(report.value.samples.map((r:any)=>r.t))].sort((a,b)=>a-b))
const values=computed(()=>new Map<string,any>(report.value.samples.map((s:any)=>[s.server+'|'+s.t,s])))
const sample=(s:string,t:number)=>values.value.get(s+'|'+t)
function average(name:string){
  const a={cards:0,owned:0,idle:0,external:0,util:0}
  for(const s of report.value.samples)if(s.server===name){a.cards+=s.cards;a.owned+=s.owned;a.idle+=s.idle;a.external+=s.external;a.util+=s.util*s.cards}
  a.util/=a.cards||1
  return a
}
const percent=(s:any)=>!s?.cards?'–':Math.round(metric.value==='util'?s.util:100*s[metric.value]/s.cards)
const tile=(s:any)=>s?.cards?{background:'color-mix(in srgb,var(--accent) '+(8+.91*Number(percent(s)))+'%,var(--surface))',color:Number(percent(s))>58?'var(--surface)':'var(--ink)'}:{}
const axis=(t:number)=>new Date((t+28800)*1000).toISOString().slice(...(days.value===1?[11,13]:[5,10]))
const tip=(s:string,t:number)=>{const r=sample(s,t);return s+' · '+new Date((t+28800)*1000).toISOString().slice(5,16).replace('T',' ')+' · '+(r?r.minutes+uiText(' 次采样，GPUQ 占用 ')+Math.round(r.owned/r.cards*100)+uiText('%，外部占用 ')+Math.round(r.external/r.cards*100)+uiText('%，空闲 ')+Math.round(r.idle/r.cards*100)+'%':uiText('无样本'))}
const cards=computed(()=>{
  const d=report.value,n=d.waits.reduce((a:number,w:any)=>a+w.count,0)
  const hrs=d.projects.reduce((a:number,g:any)=>a+g.hours,0)
  return [[uiText('占卡时长'),hrs.toFixed(1),uiText('GPU 小时')],[uiText('启动作业'),String(n),uiText('其中 ')+(d.scope['可跨机']?.count||0)+uiText(' 项允许跨机')],[uiText('等待超过一小时'),String(d.waits.reduce((a:number,w:any)=>a+w.long,0)),uiText('按启动时间统计')],[uiText('失败或失联'),String(d.projects.reduce((a:number,g:any)=>a+g.failed,0)),uiText('仅 GPU 作业')]]
})
let ticket=0,timer:ReturnType<typeof setInterval>
async function load(){
  const id=++ticket
  busy.value=true;error.value=''
  try{
    const [r,h]=await Promise.all([axios.get('/api/v2/ops/'+(recovery?'recovery':'summary?days='+days.value)),recovery?axios.get('/api/v2/runs/paused'):null])
    if(ticket===id){report.value=r.data;held.value=h?.data.runs||[];focus.value=''}
  }catch{if(ticket===id)error.value=uiText('暂时无法获取数据，请稍后刷新。')}
  finally{if(ticket===id)busy.value=false}
}
async function inspectJob(id:number){
  checking.value[id]=true
  try{
    const {data:d}=await axios.get('/api/v2/ops/jobs/'+id+'/inspect')
    inspections.value[id]={...d,summary:uiText('会话')+(d.alive===true?uiText('仍在运行，避免重复启动'):d.alive===false?uiText('已结束'):uiText('未知'))+uiText(' · 日志退出码 ')+(d.exit_code??uiText('未知'))+' · '+(d.checkpoints.join('、')||uiText('未找到已声明且非空的检查点'))}
  }catch(e:any){inspections.value[id]={summary:systemMessage(e.response?.data?.error)||uiText('远端暂不可达')}}
  finally{checking.value[id]=false}
}
async function resume(id:number){
  try{await ElMessageBox.confirm(uiText('恢复 #')+id+uiText(' 的后续分支？请确认同类错误已处理。'),uiText('恢复实验批次'))}catch{return}
  try{await axios.post('/api/v2/runs/'+id+'/resume');await load()}catch{error.value=uiText('恢复失败，请重新检查实验状态。')}
}
onMounted(()=>{load();timer=setInterval(()=>{if(!document.hidden&&!busy.value)load()},60000)})
onBeforeUnmount(()=>{ticket++;clearInterval(timer)})
</script>
<style scoped>
.ops{min-width:0;font-variant-numeric:tabular-nums}
.top,.controls,.chips,.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.top,.row{justify-content:space-between}
h1,h2,p{margin:0}h1{font-size:28px}h2{font-size:16px}p,small{color:var(--mute);font-size:13px;margin-top:6px}
a{color:var(--accent);font-weight:600;text-decoration:none;overflow-wrap:anywhere}a:hover{text-decoration:underline}
button,input{font:inherit;color:var(--ink);border:1px solid var(--line);background:var(--surface);border-radius:6px;padding:6px 11px;cursor:pointer;font-size:13px}
input{width:min(100%,245px);cursor:text}button:hover{border-color:var(--accent)}
button[aria-pressed=true]{background:var(--accent);color:var(--surface);border-color:var(--accent)}
.kpis,.panes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin:18px 0}
.kpis div,section{padding:18px;border:1px solid var(--line);background:var(--surface);border-radius:10px;min-width:0}
.kpis div{background:linear-gradient(120deg,var(--surface) 25%,color-mix(in srgb,var(--accent) 9%,var(--surface)))}
strong{display:block;font:650 28px/1.6 var(--mono);color:var(--accent)}
.recovery-kpis{grid-template-columns:repeat(3,minmax(0,1fr))}
.breakdown :first-child:is(td,th){min-width:145px}
.heat button{min-width:36px}
.panes{grid-template-columns:repeat(2,minmax(0,1fr))}
.ops>section{margin:16px 0}
.row,.incident{border-top:1px solid var(--line);margin-top:12px;padding-top:12px;font-size:13px;overflow-wrap:anywhere}
.scroll,.panes section{overflow:auto}
table{width:100%;text-align:right;font-size:13px;white-space:nowrap;border-collapse:collapse;margin-top:12px}
td,th{padding:9px 7px;border-bottom:1px solid var(--line)}
th{font-weight:500;color:var(--mute)}
td:first-child,th:first-child{text-align:left;max-width:320px;white-space:normal;overflow-wrap:anywhere}
.heat{border-spacing:3px;border-collapse:separate;text-align:center}
.heat button{border:0;font:12px var(--mono);padding:9px 4px;width:100%}
.heat td,.heat th{padding:2px;border:none}
.heat :first-child:is(td,th){position:sticky;left:0;background:var(--surface);min-width:88px}
.gap,.bar,.chips span,code,.evidence{background:var(--raised)}
.bar{border-radius:5px;height:8px;min-width:90px}.bar i{display:block;height:100%;background:var(--accent);border-radius:5px}
.tags button{overflow-wrap:anywhere;max-width:100%}.chips,.tags{margin:12px 0}.chips span{font-size:12px;padding:5px 8px;border-radius:5px}
code,.evidence{display:block;padding:7px 9px;margin:6px 0;border-radius:5px;white-space:pre-wrap;overflow-wrap:anywhere}
@media(max-width:1100px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.panes{grid-template-columns:1fr}}
@media(max-width:720px){.recovery-kpis>div:last-child{grid-column:1/-1;display:flex;align-items:center;gap:12px}.kpis,.panes{gap:8px}.kpis div,section{padding:11px}strong{font-size:21px}.controls{gap:4px}button{font-size:12px;padding:6px 7px}}
</style>
