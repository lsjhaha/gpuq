<template>
  <details class="schedule-panel" @toggle="toggle">
    <summary>{{ uiText('调度规划') }}<span>{{ summary }}</span></summary>
    <div v-if="opened" class="schedule-content">
      <p v-if="error" role="alert">{{error}}</p>
      <p v-if="!plan && !error">{{ uiText('正在读取调度器的最近一次决策…') }}</p>
      <template v-if="plan">
        <div class="plan-title">
          <strong>{{uiText(mode[plan.mode])}} · {{solver}}</strong>
          <span>{{plan.elapsed_ms??'—'}} ms · {{clock(0)}} {{ uiText('更新') }}</span>
        </div>
        <p v-if="!plan.at">{{ plan.error?uiText('本轮规划失败，正在使用原有调度策略。'):plan.mode==='legacy'?uiText('当前未启用规划器。'):uiText('正在等待首次调度。') }}</p>
        <template v-else>
          <div class="plan-grid">
            <section>
              <h3>{{ uiText('可分配 GPU') }} <small>{{ uiText('当前与预计空闲卡数') }}</small></h3>
              <div class="plan-wrap">
                <table class="host-plan">
                  <thead><tr><th>{{ uiText('服务器') }}</th><th>{{ uiText('当前') }}</th><th>{{ uiText('15 分钟后') }}</th><th>{{ uiText('1 小时后') }}</th><th>{{ uiText('预留') }}</th></tr></thead>
                  <tbody><tr v-for="h in plan.hosts" :key="h.server">
                    <th>{{h.server}}</th>
                    <td v-for="key in ['free','in15','in60']" :key="key">
                      <span class="plan-meter" aria-hidden="true"><i v-for="i in h.total" :key="i" :class="{available:i<=h[key]}"/></span>
                      {{h[key]}}<span class="subtle">/{{h.total}}</span>
                    </td>
                    <td>{{h.reserved||'—'}}</td>
                  </tr></tbody>
                </table>
              </div>
            </section>
            <section class="compare">
              <h3>{{ uiText('同轮方案对比') }} <small>{{plan.trigger==='handoff'?uiText('快速接卡'):uiText('常规调度')}}</small></h3>
              <table>
                <thead><tr><th>{{ uiText('指标') }}</th><th>{{ uiText('最佳适应') }}</th><th>{{ uiText('批量规划') }}</th></tr></thead>
                <tbody><tr v-for="item in metrics" :key="item[0]"><th>{{uiText(item[1])}}</th>
                  <td>{{plan.baseline[item[0]]}}</td><td><strong>{{plan.proposal[item[0]]}}</strong></td></tr></tbody>
              </table>
              <p>{{ uiText('按同一份卡位快照测算。四卡组按单机空闲卡数计算。实际启动前会再次检查进程、环境和租约。') }}</p>
            </section>
          </div>
          <h3>{{ uiText('排队作业') }} <small>{{ uiText('规划窗口') }} {{plan.jobs.length}} / {{plan.queued}} {{ uiText('· 仅 GPU 任务') }}</small></h3>
          <div v-if="plan.jobs.length" class="plan-wrap">
            <table><thead><tr><th>{{ uiText('作业') }}</th><th>{{ uiText('需求') }}</th><th>{{ uiText('计划') }}</th><th>{{ uiText('服务器 / GPU') }}</th><th>{{ uiText('预计启动') }}</th><th>{{ uiText('预计用时') }}</th><th>{{ uiText('硬件候选') }}</th></tr></thead>
              <tbody><tr v-for="j in plan.jobs" :key="j.id">
                <th><router-link :to="'/jobs/'+j.id">#{{j.id}} {{j.name}}</router-link></th>
                <td>{{j.count}} {{ unit('卡',j.count) }}</td><td><strong>{{uiText(action[j.action])}}</strong><small>{{uiText(reason[j.reason])||''}}</small>
                  <small v-if="j.deadline_s">{{uiText('Release by {0}',clock(j.deadline_s))}}</small></td>
                <td>{{j.server||'—'}} {{j.gpus.join(', ')}}</td><td>{{j.eta_s===0?uiText('本轮'):clock(j.eta_s)}}</td>
                <td>{{duration(j.duration_s)}}<small>{{uiText(source[j.confidence])}}</small></td>
                <td>{{j.candidates.join(localeTag==='en'?', ':'、')||'—'}}</td>
              </tr></tbody>
            </table>
          </div>
          <p v-else>{{ uiText('当前没有等待 GPU 的作业。') }}</p>
          <details v-if="plan.running.length"><summary>{{ uiText('运行中的作业 ·') }} {{plan.running.length}} {{ unit('项',plan.running.length) }}</summary>
            <div class="plan-wrap"><table><thead><tr><th>{{ uiText('作业') }}</th><th>{{ uiText('服务器') }}</th><th>{{ uiText('预计剩余') }}</th><th>{{ uiText('依据') }}</th></tr></thead>
              <tbody><tr v-for="j in plan.running" :key="j.id"><th><router-link :to="'/jobs/'+j.id">#{{j.id}} {{j.name}}</router-link></th><td>{{j.server}}</td><td>{{duration(j.eta_s)}}</td><td>{{uiText(source[j.confidence])}}</td></tr></tbody>
            </table></div>
          </details>
          <p>{{ uiText('预测仅覆盖可调度的在线服务器。未知结束时间的任务按继续运行计算。预留允许有明确时长上限的短任务回填。') }}</p>
        </template>
      </template>
    </div>
  </details>
</template>
<script setup lang="ts">
import {unit,uiText, localeTag} from '@/stores/i18n'
import {ref,shallowRef,onBeforeUnmount,computed} from 'vue'
import axios from 'axios'
const plan=shallowRef<any>(),opened=ref(false),error=ref('')
const mode:Record<string,string>={active:'实时规划',shadow:'影子对比',legacy:'原有调度'}
const action:Record<string,string>={place:'优先分配',backfill:'短任务回填',reserve:'多卡预留',wait:'等待'}
const reason:Record<string,string>={split:'空闲卡分散，单机不足',reservation_limit:'同一时间段并发额度已预留',window:'等待进入规划窗口',scheduled:'尚未到启动时间',scope:'无匹配的在线主机',limit:'并发已满',capacity:'等待可用卡组',preparing:'检查环境或准备状态'}
const source:Record<string,string>={history:'历史中位数',low:'历史样本较少',progress:'实时进度推算',bound:'声明上限',unknown:'信息不足'}
const metrics=[['jobs','可启动作业'],['gpus','本轮分配卡数'],['groups4','剩余四卡组']]
const summary=computed(()=>opened.value?uiText('收起'):uiText('查看卡位预测、预留与回填'))
const solver=computed(()=>({'best-fit':uiText('快速分配'),idle:uiText('等待可运行作业'),fallback:uiText('回退'),initializing:uiText('初始化')} as Record<string,string>)[plan.value?.engine]||plan.value?.engine)
function clock(s:number|null){
  if(s==null||!plan.value?.at)return '—'
  const d=new Date(Date.parse(plan.value.at)+1000*s)
  return (d.toDateString()===new Date().toDateString()?'':(d.getMonth()+1)+'/'+d.getDate()+' ')+d.toLocaleTimeString(localeTag.value,{hour12:false})
}
function duration(s:number|null){
  if(!s)return '—'
  if(s<60)return s+uiText(' 秒')
  return s>=3600?Math.floor(s/3600)+uiText(' 小时 ')+Math.floor(s%3600/60)+uiText(' 分'):Math.ceil(s/60)+uiText(' 分')
}
let timer:ReturnType<typeof setInterval>,busy=false
async function refresh(){
  if(busy||document.hidden)return
  busy=true
  try{plan.value=(await axios.get('/api/v2/schedule',{timeout:8000})).data;error.value=''}
  catch{error.value=uiText('暂时无法更新规划，将自动重试。')}finally{busy=false}
}
function toggle(e:Event){
  opened.value=(e.target as HTMLDetailsElement).open
  clearInterval(timer)
  if(opened.value){refresh();timer=setInterval(refresh,5000)}
}
onBeforeUnmount(()=>clearInterval(timer))
</script>
<style scoped>
.schedule-panel{margin:0 0 10px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--ink);min-width:0}
summary{padding:10px 14px;cursor:pointer;font-weight:600}
summary span,small,p,.plan-title span,.subtle{font-size:12px;font-weight:400;color:var(--mute)}
summary span,h3 small{margin-left:12px}
.schedule-content{border-top:1px solid var(--line);padding:14px;min-width:0}
.plan-title{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}
.plan-grid{display:grid;grid-template-columns:minmax(0,1.8fr) minmax(280px,1fr);gap:22px}
section{min-width:0}
h3{font-size:14px;margin:16px 0 8px}
.plan-wrap{overflow:auto;max-height:340px}
table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums;white-space:nowrap}
td,th{padding:8px 10px;text-align:right;border-bottom:1px solid var(--line);font-weight:400}
th:first-child{text-align:left}
thead th{background:var(--raised);font-weight:600;position:sticky;top:0;z-index:1}
td small{display:block}
td strong,a{color:var(--accent)}
.plan-meter{display:inline-flex;gap:2px;margin-right:6px}
i{height:10px;width:5px;background:var(--line);border-radius:1px}
i.available{background:var(--green)}
p{margin:10px 0 0;line-height:1.65}
details details{margin:12px 0 0}
details details summary{padding:5px 0;font-size:13px}
@media(max-width:1160px){.plan-grid{grid-template-columns:minmax(0,1fr)}}
@media(max-width:660px){.plan-meter{display:none}td,th{padding:7px 5px;font-size:12px}.schedule-content{padding:10px}}
</style>
