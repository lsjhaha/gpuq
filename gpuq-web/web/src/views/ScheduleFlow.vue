<template>
  <div class="flow-page" ref="root" :class="{still:paused || reduced || hidden || (live && (delayed || disabled))}">
    <header class="exp-head">
      <div><h1>{{ uiText('调度流图') }}</h1>
        <div class="flow-byline">
          <span class="live-dot" :class="{live:live&&!delayed&&!paused&&!disabled&&!!frame}"></span>
          {{live?(delayed?uiText('数据延迟'):paused?uiText('画面已暂停'):disabled?uiText('原有调度模式'):frame?uiText('跟随调度器'):uiText('等待首帧')):demo?uiText('本地演示 · 不提交作业'):uiText('历史快照 · ')+stamp}}
          <button v-if="demo" class="demo-size" @click="switchDemo">{{many?uiText('返回 3 台'):uiText('体验 100 台')}}</button>
          <span v-if="live&&frame">· {{frameTime(frame.at)}} {{ uiText('更新') }}</span>
        </div>
      </div>
      <div class="flow-actions">
        <div class="switcher layers" role="group" :aria-label="uiText('展示方式')">
          <button :aria-pressed="spatial" @click="setSpatial(true)">{{ uiText('三维') }}</button>
          <button :aria-pressed="!spatial" @click="setSpatial(false)">{{ uiText('二维') }}</button>
        </div>
        <div class="switcher" role="group" :aria-label="uiText('数据来源')">
          <button v-for="m in modes" :key="m.id" :aria-pressed="mode===m.id" @click="changeMode(m.id)">{{uiText(m.label)}}</button>
        </div>
        <button class="square" :disabled="!frame||(!live&&frames.length<2)" :aria-label="paused?uiText('播放'):uiText('暂停')" :title="paused?uiText('播放'):uiText('暂停')" @click="togglePlay">
          <el-icon><VideoPlay v-if="paused"/><VideoPause v-else/></el-icon>
        </button>
        <button class="square" :aria-label="expanded?uiText('退出全屏'):uiText('全屏')" :title="expanded?uiText('退出全屏'):uiText('全屏')" @click="expand">
          <el-icon><Close v-if="expanded"/><FullScreen v-else/></el-icon>
        </button>
      </div>
    </header>
    <p v-if="message" class="warn" role="status">{{message}}</p>
    <div v-if="frame" class="map-shell" :class="{playback:!live}">
      <div class="scorebar">
        <div class="counter"><span>{{ uiText('运行中') }}</span><b>{{frame.running.length-unverified}}</b><small>{{ unit('项',frame.running.length-unverified) }}</small></div>
        <div class="counter"><span>{{ uiText('排队中') }}</span><b>{{frame.queued}}</b><small>{{ unit('项',frame.queued) }}</small></div>
        <div class="counter"><span>{{ uiText('当前空闲') }}</span><b>{{available}}</b><small>/ {{total}}</small></div>
        <div class="counter"><span>{{ uiText('已预留') }}</span><b>{{guarded}}</b><small>{{ unit('张',guarded) }}</small></div>
        <div class="forecast"><span>{{ uiText('预计空闲') }}</span><span v-for="t in forecasts" :key="t.label">{{t.label}} <b>{{t.count}}</b> {{ unit('张',t.count) }}</span></div>
      </div>
      <FleetMap v-if="spatial" :key="mode+many+archivePage" :frame="frame" :focus="focus" :filter="filter" :still="paused||reduced||hidden||delayed||disabled"
          :tourable="live&&tasks.length>1&&!search" @query="setSearch" :touring="touring" @tour="toggleTour" @job="choose" @host="chooseHost"/>
      <div v-else class="map-content">
        <div class="lane-head">
          <div class="lane-title"><strong>{{ uiText('GPU 作业') }}</strong>
            <button v-if="filter" @click="filter=''" class="clear">{{filter}} ×</button>
            <small v-else>{{tasks.length}} {{ unit('项',tasks.length) }}</small>
            <div class="pages" v-if="jobPages>1"><button :aria-label="uiText('上一页作业')" @click="turnJob(-1)">‹</button>{{jobPage+1}}/{{jobPages}}<button :aria-label="uiText('下一页作业')" @click="turnJob(1)">›</button></div>
          </div>
          <button v-if="live&&tasks.length>1" class="tour" :aria-pressed="touring" @click="toggleTour">
            <i></i>{{touring?uiText('自动巡览'):uiText('恢复巡览')}}
          </button>
          <span v-else class="pass-caption">{{engine}}</span>
          <div class="lane-title"><strong>{{ uiText('服务器') }}</strong><small>{{frame.hosts.length}} {{ unit('台',frame.hosts.length) }}</small>
            <div class="pages" v-if="hostPages>1"><button :aria-label="uiText('上一页服务器')" @click="turnHost(-1)">‹</button>{{hostPage+1}}/{{hostPages}}<button :aria-label="uiText('下一页服务器')" @click="turnHost(1)">›</button></div>
            <span class="slot-heading">{{ uiText('GPU 卡号') }}</span>
          </div>
        </div>
        <div class="map-body">
          <div class="nodes jobs-lane">
            <div v-if="!jobList.length" class="empty-lane">{{ uiText('暂无匹配作业') }}</div>
            <div v-for="j in jobList" :key="j.id" class="node-slot">
              <button class="job-node" :aria-label="j.name+' · #'+j.id+' · '+uiText(labels[j.action])" :data-state="j.action" :aria-pressed="focus?.id===j.id" :title="j.name+' · '+uiText(labels[j.action])"
                @click="choose(j)" @mousemove="hover=j.id" @mouseleave="hover=null">
                <span class="job-number">#{{j.id}}</span><span class="job-name">{{j.name}}</span>
                <span class="job-count">{{j.count||j.gpus.length}} {{ unit('卡',j.count||j.gpus.length) }}</span>
                <i class="connector"></i>
              </button>
            </div>
          </div>
          <div class="network" aria-hidden="true">
            <svg class="routes" preserveAspectRatio="none" viewBox="0 0 1000 1000">
              <g v-for="wire in wires" :key="wire.key" :data-state="wire.state"
                 :class="{on:wire.on,ghost:wire.ghost}" :style="{'--beat':wire.offset+'s'}">
                <path class="line" :d="wire.d" vector-effect="non-scaling-stroke"/>
                <path v-if="!wire.ghost" class="packet" :d="wire.d" pathLength="200" vector-effect="non-scaling-stroke"/>
              </g>
            </svg>
            <div class="hub">
              <svg viewBox="-100 -100 200 200">
                <circle class="orbit" r="94"/>
                <g class="dial"><path v-for="i in 60" :key="i" :transform="'rotate('+6*i+')'" :d="i%5?'M 0 -78 v 3':'M 0 -82 v 9'"/></g>
                <circle class="arc" r="66"/><circle class="track" r="57"/>
                <circle class="inner-arc" r="57"/>
                <g class="core">
                  <rect x="-32" y="-32" width="64" height="64" rx="16"/>
                  <path d="M -14 6 V -5 M -5 12 V -13 M 5 8 V -9 M 14 2 V -3" stroke-width="5.7" stroke-linecap="round"/>
                </g>
              </svg>
              <span>{{frame.mode==='shadow'?uiText('影子对比'):frame.trigger==='handoff'?uiText('快速接卡'):frame.engine==='idle'?uiText('运行中作业'):uiText('批量规划')}}</span>
            </div>
          </div>
          <div class="nodes hosts-lane">
            <div v-if="!hostList.length" class="empty-lane">{{ uiText('暂无在线服务器') }}</div>
            <div v-for="h in hostList" :key="h.server" class="node-slot">
              <button class="host-node" :class="{linked:target===h.server,candidate:isCandidate(h.server),offline:unavailable(h)}"
                :data-state="target===h.server?focus?.action:''" :aria-pressed="filter===h.server"
                :title="h.server+' · '+model(h)+' · '+(unavailable(h)?statusText(h)+' '+lastSeen(h):h.available.length+uiText(' 张空闲'))+uiText(' · 点击筛选作业')" @click="chooseHost(h.server)">
                <i class="connector"></i>
                <span class="hostname"><b>{{h.server}}</b><small>{{unavailable(h)?statusText(h):model(h)}}</small></span>
                <span class="cards" :style="{'--cols':Math.min(8,Math.max(1,h.indices.length))}">
                  <span v-for="c in h.indices.map(i=>slot(h,i,frame!,focus))" :key="c.i" :title="c.title" :aria-label="c.title"
                    :data-state="c.state" :class="{marked:c.marked,reserved:c.reserved}">{{c.i}}</span>
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>
      <div class="flow-legend">
          <span v-for="entry in legend" :key="entry[0]" :data-state="entry[0]"><i/>{{uiText(entry[1])}}</span>
          <span v-if="unverified" data-state="unverified"><i/>{{ uiText('上次运行，待核实') }} {{unverified}} {{ unit('项',unverified) }}</span>
          <span v-if="frame.paused_count">{{ uiText('作业已暂停') }} {{frame.paused_count}} {{ unit('项',frame.paused_count) }}</span>
          <small v-if="!demo&&!frame.paused_count&&!unverified">{{ uiText('橙色下划线表示预留卡位') }}</small>
      </div>
      <div class="inspector" v-if="focus" :data-state="focus.action">
        <div class="inspector-main">
          <span class="tag">{{uiText(labels[focus.action])}}</span>
          <strong>#{{focus.id}} {{focus.name}}</strong>
          <span v-if="target" class="destination">→ {{target}} · GPU {{focus.gpus.join(', ')}}</span>
          <span v-else-if="focus.server" class="destination">{{ uiText('预计') }} {{focus.server}}</span>
          <router-link v-if="!demo" :to="'/jobs/'+focus.id">{{ uiText('作业详情 ↗') }}</router-link>
        </div>
        <div class="explanation">
          <span>{{demo&&frame.focus===focus.id?frame.caption:explain(focus)}}</span>
          <span v-if="focus.wait_s&&focus.wait_s>=60">{{ uiText('已等待') }} {{duration(focus.wait_s)}}</span>
          <span class="decision" v-if="!demo">{{engine}}</span>
          <span v-if="focus.candidates?.length&&!demo">{{ uiText('硬件候选 ·') }} {{focus.candidates.length>6?focus.candidates.length+uiText(' 台服务器'):focus.candidates.join('、')}}</span>
        </div>
      </div>
      <div v-else class="inspector"><span v-if="search||filter">{{ uiText('暂无匹配作业') }}</span><template v-else>{{ uiText('当前没有可显示的作业。') }}<button @click="changeMode('demo')">{{ uiText('观看调度演示') }}</button></template></div>
      <div v-if="mode==='history'" class="archive">
        <button :disabled="loading||!more" @click="older">{{ uiText('更早记录') }}</button>
        <span>{{archivePage?(uiText('历史第 ')+(archivePage+1)+uiText(' 页')):uiText('最近记录')}} · {{stamp}}</span>
        <button :disabled="loading||!archivePage" @click="newer">{{ uiText('较新记录') }}</button>
      </div>
      <div class="player" v-if="!live">
        <button class="square" :aria-label="uiText('上一步')" :disabled="!index" @click="seek(index-1)"><el-icon><ArrowLeft/></el-icon></button>
        <input type="range" :aria-label="uiText('规划快照')" min="0" :max="Math.max(0,frames.length-1)" :value="index" @input="seek(Number(($event.target as HTMLInputElement).value))"/>
        <button class="square" :aria-label="uiText('下一步')" :disabled="index>=frames.length-1" @click="seek(index+1)"><el-icon><ArrowRight/></el-icon></button>
        <span>{{index+1}} / {{frames.length}} · {{frameTime(frame.at)}}</span>
        <button class="speed" @click="speed=speed===1?2:speed===2?0.5:1">{{speed}}×</button>
      </div>
    </div>
    <div v-else class="panel flow-loading">{{loading?uiText('正在读取调度快照…'):uiText('暂无调度快照')}} <button @click="changeMode('demo')">{{ uiText('观看调度演示') }}</button></div>
    <div class="footnote">
      <span>{{note}}</span>
      <router-link to="/jobs">{{ uiText('查看作业池 →') }}</router-link>
    </div>
  </div>
</template>
<script setup lang="ts">
import {unit,uiText, localeTag} from '@/stores/i18n'
import {computed,onBeforeUnmount,onMounted,ref,shallowRef,watch} from 'vue'
import {ArrowLeft,ArrowRight,FullScreen,Close,VideoPlay,VideoPause} from '@element-plus/icons-vue'
import FleetMap from '@/components/FleetMap.vue'
import axios from 'axios'
import {decision,duration,explain,frameTime,fleetDemo,labels,model,slot,walkthrough,unavailable,lastSeen,statusText,type Frame,type Task} from '@/stores/scheduleFlow'
type Mode='live'|'history'|'demo'
const modes=[{id:'live',label:'实时'},{id:'history',label:'回放'},{id:'demo',label:'演示'}] as const
const legend=[['running','运行中'],['place','拟分配'],['reserve','预留'],['backfill','回填'],['wait','等待'],['free','空闲'],['other','其他占用 / 暂不可用']]
const many=ref(false)
function switchDemo(){
  search.value=''
  many.value=!many.value
  frames.value=many.value?fleetDemo():walkthrough()
  filter.value='';pin.value=hover.value=null;jobPage.value=hostPage.value=0
  arm()
}
const spatial=ref(true)
try{spatial.value=localStorage.getItem('gpuq.flow.view')!=='2d'}catch{}
function setSpatial(value:boolean){
  search.value='';spatial.value=value;hover.value=null
  try{localStorage.setItem('gpuq.flow.view',value?'3d':'2d')}catch{}
}
const mode=ref<Mode>('live'),frames=shallowRef<Frame[]>([]),index=ref(0),speed=ref(1)
const live=computed(()=>mode.value==='live'),demo=computed(()=>mode.value==='demo')
const paused=ref(false),loading=ref(true),delayed=ref(false),disabled=ref(false),error=ref('')
const reduced=ref(false),hidden=ref(document.hidden),expanded=ref(false),root=ref<HTMLElement>()
const frame=computed(()=>frames.value[index.value])
const unverified=computed(()=>frame.value?.running.filter(j=>j.action==='unverified').length||0)
const stamp=computed(()=>frame.value?new Date(frame.value.at).toLocaleString(localeTag.value,{hour12:false}):'')
const message=computed(()=>error.value || (live.value&&disabled.value?uiText('当前使用原有调度策略，流图未更新。'):''))
const engine=computed(()=>{
  const f=frame.value
  if(!f)return ''
  if(demo.value)return uiText('演示 · ')+(index.value+1)+' / '+frames.value.length
  return decision(f)
})
const note=computed(()=>{
  if(demo.value)return uiText('演示按步骤播放，使用虚拟作业和服务器。')
  if(!live.value)return uiText('按调度变化回放。每页最多 80 帧，历史保留 31 天或最近 2 万次变化。')
  const n=frame.value?.jobs.length??0
  const skipped=(frame.value?.queued??0)-n+(frame.value?.jobs.filter(j=>j.reason==="window").length??0)
  return (skipped>0?uiText('有 ')+skipped+uiText(' 项等待进入规划窗口。'):'')+uiText('点击作业追踪去向，点击服务器筛选关联作业。')
})
const total=computed(()=>frame.value.hosts.reduce((n,h)=>n+(unavailable(h)?0:h.indices.length),0))
const available=computed(()=>frame.value.hosts.reduce((n,h)=>n+h.available.length,0))
const guarded=computed(()=>frame.value.jobs.filter(j=>j.action==='reserve').reduce((n,j)=>n+j.gpus.length,0))
const forecasts=computed(()=>[{label:uiText('15 分钟后'),count:frame.value.hosts.reduce((n,h)=>n+h.in15,0)},{label:uiText('1 小时后'),count:frame.value.hosts.reduce((n,h)=>n+h.in60,0)}])
const filter=ref(''),hover=ref<number|null>(null),pin=ref<number|null>(null),jobPage=ref(0),hostPage=ref(0)
const tasks=computed(()=>frame.value?[...frame.value.jobs,...frame.value.running].filter(j=>
  !filter.value||j.server===filter.value||j.action==='wait'&&j.candidates?.includes(filter.value)):[])
const jobPages=computed(()=>Math.max(1,Math.ceil(tasks.value.length/11)))
const hostPages=computed(()=>Math.max(1,Math.ceil((frame.value?.hosts.length||0)/9)))
const jobList=computed(()=>tasks.value.slice(jobPage.value*11,jobPage.value*11+11))
const hostList=computed(()=>frame.value?.hosts.slice(hostPage.value*9,hostPage.value*9+9)??[])
const search=ref('')
function setSearch(q:string){
  search.value=q.toLowerCase()
  if(q)touring.value=false
}
const focus=computed<Task|undefined>(()=>{
  const list=spatial.value?tasks.value.filter(j=>!search.value||('#'+j.id+' '+j.name+' '+j.server).toLowerCase().includes(search.value)):jobList.value
  return list.find(j=>j.id===hover.value)||list.find(j=>j.id===pin.value)||
    list.find(j=>j.id===tourId.value)||list.find(j=>j.id===frame.value?.focus)||list.find(j=>j.action!=='running')||
    list.find(j=>j.eta_s!=null)||list[0]
})
const target=computed(()=>focus.value?.action==='wait'?'':focus.value?.server)
function isCandidate(host:string){return host!==target.value&&focus.value?.candidates?.includes(host)}
function choose(j:Task){
  if(live.value)touring.value=false
  if(!live.value&&!paused.value)togglePlay()
  jobPage.value=Math.max(0,Math.floor(tasks.value.findIndex(row=>row.id===j.id)/11))
  pin.value=j.id
  const i=frame.value.hosts.findIndex(h=>h.server===j.server)
  if(i>=0)hostPage.value=Math.floor(i/9)
}
function chooseHost(name:string){if(!live.value&&!paused.value)togglePlay();tourId.value=null;touring.value=false;filter.value=filter.value===name?'':name}
watch(filter,()=>{jobPage.value=0;hover.value=pin.value=null})
watch(frame,f=>{
  if(!f)return
  if(live.value&&f.jobs.length&&pin.value==null&&touring.value&&
    !tasks.value.some(j=>j.id===tourId.value)){tourId.value=null;jobPage.value=0}
  if(filter.value&&!f.hosts.some(h=>h.server===filter.value))filter.value=''
  jobPage.value=Math.min(jobPages.value-1,jobPage.value)
  hostPage.value=Math.min(hostPages.value-1,hostPage.value)
  if(live.value&&pin.value!=null){
    const pos=tasks.value.findIndex(j=>j.id===pin.value)
    if(pos>=0)jobPage.value=Math.floor(pos/11)
    else pin.value=null
  }
})
function turnJob(by:number){touring.value=false;jobPage.value=(jobPage.value+by+jobPages.value)%jobPages.value;hover.value=pin.value=null}
function turnHost(by:number){touring.value=false;hostPage.value=(hostPage.value+by+hostPages.value)%hostPages.value;filter.value=''}
const wires=computed(()=>{
  const paths=[] as {key:string;d:string;on:boolean;ghost:boolean;state:string;offset:number}[]
  const selected=focus.value
  jobList.value.forEach((j,i)=>{
    const y=(i+.5)*1000/jobList.value.length
    paths.push({key:'in'+j.id,d:'M0 '+y+' C 240 '+y+' 240 500 500 500',on:selected?.id===j.id,
      ghost:j.action==='wait'||j.action==='unverified',state:j.action,offset:-i*.73})
  })
  hostList.value.forEach((h,i)=>{
    const y=(i+.5)*1000/hostList.value.length
    const linked=jobList.value.find(j=>j.server===h.server&&j.action!=='wait')
    const on=h.server===target.value
    const candidate=isCandidate(h.server)
    paths.push({key:'out'+h.server,d:'M500 500 C 760 500 760 '+y+' 1000 '+y,on:on||!!candidate,
      ghost:unavailable(h)||!on&&(!!candidate||!linked),state:on?selected!.action:candidate?'wait':linked?.action||'other',offset:-i*.59})
  })
  return paths.sort((a,b)=>Number(a.on)-Number(b.on))
})
let controller:AbortController|undefined,timer:ReturnType<typeof setInterval>,playTimer:ReturnType<typeof setTimeout>
const touring=ref(true),tourId=ref<number|null>(null)
let tourTimer:ReturnType<typeof setInterval>
function toggleTour(){
  touring.value=!touring.value
  if(touring.value)pin.value=null
  else pin.value=focus.value?.id??null
}
function rotate(){
  if(!live.value||disabled.value||!touring.value||paused.value||hover.value!=null||hidden.value||delayed.value||tasks.value.length<2)return
  const pos=(tasks.value.findIndex(j=>j.id===focus.value?.id)+1)%tasks.value.length
  tourId.value=tasks.value[pos].id
  jobPage.value=Math.floor(pos/11)
  const dest=frame.value.hosts.findIndex(h=>h.server===tasks.value[pos].server)
  if(dest>=0)hostPage.value=Math.floor(dest/9)
}
const archivePage=ref(0),more=ref(true)
const cursors:string[]=[]
async function earlierPage(page:number,before:string){
  if(controller||mode.value!=='history')return
  clearTimeout(playTimer)
  paused.value=true
  const req=new AbortController()
  controller=req;loading.value=true
  try{
    const {data}=await axios.get('/api/v2/ops/frames',{params:{before,limit:80},signal:req.signal,timeout:8000})
    if(req.signal.aborted)return
    error.value=''
    if(!data.frames.length){more.value=false;error.value=uiText('没有更早的调度记录。');return}
    more.value=data.more
    cursors[page]=before
    archivePage.value=page
    filter.value=search.value='';pin.value=hover.value=null;jobPage.value=hostPage.value=0
    index.value=0;frames.value=data.frames
  }catch{
    if(!req.signal.aborted)error.value=uiText('读取历史记录失败，请重试。')
  }finally{if(controller===req){controller=undefined;loading.value=false}}
}
function older(){earlierPage(archivePage.value+1,frames.value[0].at)}
function newer(){
  if(archivePage.value<=1)changeMode('history')
  else earlierPage(archivePage.value-1,cursors[archivePage.value-1])
}
async function read(){
  if(hidden.value||demo.value||controller||live.value&&paused.value)return
  const current=mode.value,req=new AbortController()
  controller=req
  try{
    const {data,headers}=await axios.get('/api/v2/schedule/frames',{params:live.value?{}:{history:1},signal:req.signal,timeout:8000})
    if(req.signal.aborted||current!==mode.value)return
    disabled.value=data.mode==='legacy'
    if(current==='history'&&!data.frames.length){
      const saved=await axios.get('/api/v2/ops/frames',{params:{limit:80},signal:req.signal,timeout:8000})
      if(req.signal.aborted)return
      data.frames=saved.data.frames
      more.value=saved.data.more
    }
    if(data.frames.length && (current==='history'||data.frames[0].at!==frame.value?.at)){
      const incoming:Frame=data.frames[0]
      if(current==='live'&&pin.value==null&&touring.value){
        const next=incoming.jobs.find(j=>!frame.value?.jobs.some(old=>old.id===j.id&&old.action===j.action))
        if(next){tourId.value=next.id;jobPage.value=0}
      }
      frames.value=data.frames
    }
    error.value=data.error?uiText('本轮规划暂不可用，保留最近一次快照。'):''
    if(!data.frames.length&&frame.value)error.value=uiText('等待调度器重新发布快照，已保留上次画面。')
    const serverTime=Date.parse(headers.date)||Date.now()
    if(current==='live'&&!error.value&&frame.value&&!disabled.value){
      const age=Math.floor((serverTime-Date.parse(frame.value.at))/1000)
      if(age>60)error.value=uiText('调度快照已 ')+duration(age)+uiText(' 未更新，正在等待新数据。')
    }
    delayed.value=!!error.value
    if(current==='history'){
      paused.value=data.frames.length<2||reduced.value
      arm()
    }
  }catch(e){
    if(!req.signal.aborted){error.value=uiText('暂时无法读取调度快照，已保留上次画面。');delayed.value=true}
  }finally{if(controller===req){controller=undefined;loading.value=false}}
}
function changeMode(value:Mode){
  if(value===mode.value&&value!=='history')return
  controller?.abort();controller=undefined;clearTimeout(playTimer)
  filter.value='';pin.value=hover.value=tourId.value=null;jobPage.value=hostPage.value=0;touring.value=!reduced.value
  index.value=0;paused.value=value==='demo'&&reduced.value;error.value='';disabled.value=delayed.value=false
  many.value=false;search.value='';archivePage.value=0;more.value=true;cursors.length=0
  mode.value=value;frames.value=value==='demo'?walkthrough():[];loading.value=value!=='demo'
  if(value!=='demo')read()
  arm()
}
function arm(){
  clearTimeout(playTimer)
  if(live.value||paused.value||hidden.value||!frames.value.length)return
  playTimer=setTimeout(()=>{
    if(index.value>=frames.value.length-1){paused.value=true;return}
    index.value++
    if(demo.value){filter.value='';pin.value=hover.value=null}
    arm()
  },(demo.value?4200:1800)/speed.value)
}
watch(speed,arm)
watch(localeTag,()=>{if(demo.value)frames.value=many.value?fleetDemo():walkthrough()})
function seek(n:number){clearTimeout(playTimer);paused.value=true;filter.value='';pin.value=hover.value=null;index.value=n}
function togglePlay(){
  paused.value=!paused.value
  if(live.value){
    if(paused.value){controller?.abort();controller=undefined}
    else read()
  }else{
    if(!paused.value&&index.value===frames.value.length-1)index.value=0
    arm()
  }
}
function visibility(){
  hidden.value=document.hidden
  if(!hidden.value&&(live.value||!frames.value.length))read()
  arm()
}
const motion=matchMedia('(prefers-reduced-motion: reduce)')
function syncMotion(){reduced.value=motion.matches;if(reduced.value)touring.value=false;if(reduced.value&&!live.value){paused.value=true;arm()}}
function syncFull(){expanded.value=document.fullscreenElement===root.value}
async function expand(){
  if(document.fullscreenElement)await document.exitFullscreen()
  else if(root.value?.requestFullscreen)await root.value.requestFullscreen().catch(()=>{error.value=uiText('浏览器未允许全屏。')})
}
onMounted(()=>{
  syncMotion();read()
  tourTimer=setInterval(rotate,5000)
  timer=setInterval(()=>{if(live.value)read()},3000)
  document.addEventListener('visibilitychange',visibility)
  document.addEventListener('fullscreenchange',syncFull)
  motion.addEventListener('change',syncMotion)
})
onBeforeUnmount(()=>{
  controller?.abort();clearInterval(timer);clearInterval(tourTimer);clearTimeout(playTimer)
  document.removeEventListener('visibilitychange',visibility)
  document.removeEventListener('fullscreenchange',syncFull)
  motion.removeEventListener('change',syncMotion)
})
</script>
<style scoped>
.flow-page{
  --teal:#008272;--blue:#2765cc;--amber:#ad5c05;--purple:#8153cc;--slate:#697a92;--faint:#d8e0ea;
  --dot:#cadadf;--grid:#f5f9fa;--node:#ffffff;--grid-halo:#e1f3ef;--core:#122c33;
  --tone:var(--teal);--rule:1px solid var(--line);
  font-variant-numeric:tabular-nums;min-width:0;
}
:global(html.dark .flow-page){
  --teal:#4be1c1;--blue:#83baff;--amber:#ffc071;--purple:#c3a4ff;--slate:#adbbcf;--faint:#354653;
  --dot:#283d47;--grid:#121e27;--node:#1b2b36;--grid-halo:#12403e;--core:#0c262d
}
.flow-page:fullscreen{padding:22px 3vw 34px;overflow:auto;background:var(--canvas)}
.flow-page button{background:none;color:inherit;cursor:pointer;border:0;margin:0;padding:0;font:inherit}
.flow-page .job-node[data-state=wait] .connector{background:var(--node)}
.flow-page button:disabled{cursor:default;opacity:.45}
.flow-page a,.inspector button,.flow-loading button{color:var(--accent);text-decoration:none;font-weight:600}
.flow-page a:hover{text-decoration:underline}
.flow-actions,.flow-byline,.switcher,.square,.scorebar,.counter,.forecast,.lane-title,.pages,.flow-legend,.flow-legend span,.player,.inspector-main,.explanation,.footnote{display:flex;align-items:center}
.flow-page .exp-head{margin-bottom:16px}
.flow-actions{gap:8px}
.flow-byline{margin-top:6px;color:var(--mute);font-size:13px;gap:6px}
.live-dot{height:7px;width:7px;border-radius:50%;background:var(--slate);margin-right:3px}
.live-dot.live{background:var(--teal);box-shadow:0 0 0 4px color-mix(in srgb,var(--teal) 12%,transparent)}
.switcher,.flow-page .square,.flow-page .speed{background:var(--surface);border:var(--rule);border-radius:8px;color:var(--mute);height:36px;box-sizing:border-box}
.switcher{padding:3px;gap:2px}
.switcher button{padding:0 17px;height:100%;border-radius:5px;font-weight:500;font-size:13px}
.switcher button[aria-pressed=true]{background:var(--raised);color:var(--accent);font-weight:650}
.flow-page .square{width:36px;justify-content:center;font-size:19px}
.flow-page .square:hover,.switcher button:hover,.flow-page .speed:hover{color:var(--teal);background:var(--raised)}
.warn{color:var(--amber);margin:0 0 10px}
.map-shell{background:var(--surface);border:var(--rule);border-radius:12px;overflow:hidden;box-shadow:0 3px 14px #0d344207}
.scorebar{padding:15px 0;border-bottom:var(--rule)}
.counter{padding:0 2.1%;gap:6px;white-space:nowrap}
.counter+.counter{border-left:var(--rule)}
.counter span,.forecast span,.lane-title small,.pass-caption,.slot-heading,.explanation,.footnote{font-size:13px;color:var(--mute)}
.counter b{font-size:23px;line-height:1.15;letter-spacing:-.6px;margin-left:4px}
.counter small{color:var(--mute);font-size:12px}
.counter:first-child b{color:var(--teal)}
.forecast{gap:18px;margin-left:auto;margin-right:2.1%}
.forecast b{color:var(--ink);margin-left:3px;font-size:15px}
.map-content{
  --layout:minmax(0,30%) minmax(0,32%) minmax(0,38%);
  padding:0 2%;background-color:var(--grid);
  background-image:radial-gradient(circle,var(--dot) .75px,transparent 1px),radial-gradient(ellipse 26% 58% at 46% 50%,var(--grid-halo),transparent);
  background-size:16px 16px,auto;
}
.lane-head,.map-body{display:grid;grid-template-columns:var(--layout)}
.lane-head{align-items:center;height:47px}
.lane-title{gap:9px;white-space:nowrap}
.lane-title strong{font-size:14px;font-weight:650}
.lane-title .clear{padding:0 7px;border-radius:4px;color:var(--accent);font-size:12px;background:var(--raised)}
.flow-page .tour{display:flex;align-items:center;justify-self:center;gap:6px;color:var(--mute);font-size:12px;padding:3px 8px;background:var(--grid);border:var(--rule);border-radius:20px}
.tour i{width:7px;height:7px;background:var(--slate);border-radius:50%}
.tour[aria-pressed=true] i{background:var(--teal)}
.flow-page .tour:hover{border-color:var(--teal)}
.pass-caption{text-align:center;font:12px var(--mono);letter-spacing:.03em}
.pages{gap:3px;font-size:11px;color:var(--mute);margin-left:auto}
.pages button{width:20px;height:24px;line-height:20px;font-size:18px}
.slot-heading{margin-left:auto;font-size:12px}
.map-body{height:clamp(458px,calc(100dvh - 398px),705px)}
.playback .map-body{height:clamp(395px,calc(100dvh - 440px),660px)}
.flow-page:fullscreen .playback .map-body{height:clamp(396px,calc(100dvh - 405px),850px)}
.flow-page:fullscreen .map-body{height:clamp(460px,calc(100dvh - 348px),950px)}
.nodes{display:flex;flex-direction:column;min-width:0}
.node-slot{position:relative;flex:1;display:flex;align-items:center;min-height:0;min-width:0}
.empty-lane{margin:auto 0;text-align:center;color:var(--mute)}
[data-state=running]{--tone:var(--teal)}
[data-state=wait]{--tone:var(--slate)}
[data-state=place]{--tone:var(--blue)}
[data-state=reserve]{--tone:var(--amber)}
[data-state=backfill]{--tone:var(--purple)}
[data-state=free]{--tone:var(--node)}
[data-state=other]{--tone:var(--faint)}
.flow-page .job-node,.flow-page .host-node{
  position:relative;width:100%;min-width:0;background:var(--node);height:min(86%,54px);border:var(--rule);
  box-sizing:border-box;display:flex;align-items:center;gap:10px;padding:0 14px;border-radius:8px;
  text-align:left;box-shadow:0 2px 3px #10273904;transition:background .18s,border-color .18s,box-shadow .18s;
}
.flow-page .host-node{height:min(82%,67px);justify-content:space-between;--tone:var(--slate)}
.flow-page .host-node.linked[data-state=running]{--tone:var(--teal)}
.flow-page .host-node.linked[data-state=place]{--tone:var(--blue)}
.flow-page .host-node.linked[data-state=reserve]{--tone:var(--amber)}
.flow-page .host-node.linked[data-state=backfill]{--tone:var(--purple)}
.job-node[aria-pressed=true],.flow-page .host-node.linked,.flow-page .host-node:hover{
  border-color:var(--tone);background:color-mix(in srgb,var(--tone) 7%,var(--node));
  box-shadow:0 0 0 3px color-mix(in srgb,var(--tone) 9%,transparent)
}
.flow-page .host-node.candidate{border:1px dashed var(--slate)}
.job-number,.job-count{flex:none;font:600 12px var(--mono);color:var(--tone)}
.job-name,.hostname b,.hostname small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.job-name{font-size:13px;font-weight:500;letter-spacing:-.15px}
.job-count{margin-left:auto;font:500 12px system-ui,sans-serif;white-space:nowrap}
.connector{position:absolute;width:8px;height:8px;border:2px solid var(--node);border-radius:50%;background:var(--tone);right:-5px;box-shadow:0 0 0 1px var(--tone);z-index:1}
.host-node .connector{left:-5px}
.hostname{display:grid;min-width:0;line-height:1.35}
.hostname b{font:600 14px var(--mono)}
.hostname small{font-size:11px;color:var(--mute);margin-top:3px}
.cards{display:grid;grid-template-columns:repeat(var(--cols),1fr);gap:4px;flex:0 0 69%;min-width:0;max-width:350px}
.cards span{
  position:relative;border:1px solid color-mix(in srgb,var(--tone) 26%,transparent);border-radius:5px;
  display:grid;place-items:center;height:clamp(23px,2.3vw,34px);font:600 12px var(--mono);
  background:color-mix(in srgb,var(--tone) 13%,var(--node));color:var(--tone);
  transition:background .3s,color .3s,box-shadow .2s;
}
.cards span[data-state=other]{color:var(--mute);background:var(--raised);border-color:var(--line)}
.cards span[data-state=free]{color:var(--mute);border:1px dashed var(--slate)}
.cards span.marked{background:var(--tone);color:var(--node);box-shadow:0 0 10px color-mix(in srgb,var(--tone) 21%,transparent)}
.cards span.reserved:after{content:"";position:absolute;bottom:1px;left:13%;width:74%;height:3px;border-radius:2px;background:var(--amber);box-shadow:0 0 0 1px var(--node)}
.network{position:relative;isolation:isolate}
.routes{position:absolute;inset:0;width:100%;height:100%;overflow:visible;fill:none}
.line{stroke:var(--tone);opacity:.28;stroke-width:1.3}
.on .line{opacity:.82;stroke-width:2}
.ghost .line{stroke-dasharray:5 6}
.ghost:not(.on) .line{stroke:var(--slate);opacity:.18}
.packet{stroke:var(--tone);stroke-width:2;opacity:.55;stroke-linecap:round;stroke-dasharray:7 193;animation:travel 4.6s linear infinite;animation-delay:var(--beat)}
.on .packet{stroke-width:3;opacity:1;stroke-dasharray:11 89;animation-duration:2.8s;filter:drop-shadow(0 0 4px var(--tone))}
@keyframes travel{to{stroke-dashoffset:-200}}
.hub{position:absolute;left:50%;top:50%;width:min(54%,205px);transform:translate(-50%,-50%);text-align:center;filter:drop-shadow(0 0 20px var(--grid-halo))}
.hub svg{display:block;width:100%;overflow:visible;stroke:var(--teal);fill:none}
.hub span{position:absolute;top:calc(100% + 10px);left:50%;transform:translateX(-50%);font-size:12px;letter-spacing:.15em;font-weight:600;white-space:nowrap;color:var(--teal)}
.orbit{opacity:.36;stroke-width:.7;stroke-dasharray:2 4}
.arc,.inner-arc{animation:sweep 14s linear infinite}
.dial{opacity:.55;stroke-width:1.3}
.arc{stroke-width:2.4;stroke-dasharray:78 34 8 87.345;stroke-linecap:round;animation-duration:14s}
.inner-arc{stroke-dasharray:5.9 12;stroke-width:2;animation-name:reverse-sweep;animation-duration:30s}
.track{fill:var(--node);stroke:var(--line);stroke-width:5}
.core rect{fill:var(--core);stroke:var(--teal);stroke-width:1.5}
.core path{stroke:#83f0cf}
@keyframes sweep{to{stroke-dashoffset:-414.69}}
@keyframes reverse-sweep{to{stroke-dashoffset:358}}
.still :is(.dial,.arc,.inner-arc,.packet){animation-play-state:paused}
.flow-legend{min-height:49px;gap:20px;flex-wrap:wrap}
.flow-legend span{gap:6px;color:var(--mute);font-size:12px}
.flow-legend i{display:block;width:10px;height:10px;border-radius:3px;background:var(--tone)}
.flow-legend [data-state=free] i{border:1px dashed var(--slate)}
.flow-legend small{color:var(--mute);margin-left:auto}
.inspector,.player{padding:15px 2%;border-top:var(--rule)}
.inspector-main{gap:12px;flex-wrap:wrap;line-height:1.6}
.inspector-main strong{font-size:14px;overflow-wrap:anywhere}
.tag{color:var(--tone);background:color-mix(in srgb,var(--tone) 10%,transparent);border-radius:5px;padding:2px 8px;font-size:12px;font-weight:650;white-space:nowrap}
.destination{font:600 13px var(--mono);color:var(--tone)}
.inspector-main a{font-size:13px;margin-left:auto}
.explanation{gap:6px 23px;flex-wrap:wrap;margin-top:7px}
.player{gap:12px;font:12px var(--mono);padding-block:10px}
.player input{accent-color:var(--teal);flex:1;min-width:36px;cursor:pointer}
.player .square{width:26px;height:26px;font-size:14px}
.player .speed{height:26px;width:46px}
.footnote{color:var(--mute);justify-content:space-between;margin-top:12px;gap:10px}
.footnote a{white-space:nowrap}
@media(max-width:1260px){
  .map-content{--layout:minmax(0,31%) minmax(0,29%) minmax(0,40%)}
  .counter{padding:0 1.6%}
  .forecast{gap:12px}
  .forecast span:first-child,.flow-legend small{display:none}
  .flow-page .host-node,.flow-page .job-node{gap:7px;padding:0 10px}
  .cards{gap:3px}
  .flow-legend{gap:12px}
}
@media(max-width:980px){
  .counter{flex:1;justify-content:center}
  .forecast{display:none}
  .cards{flex-basis:64%;gap:2px}
  .hostname b{font-size:12px}
  .cards span{font-size:11px}
  .flow-page .job-node{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:6px}
  .job-name{font-size:12px}
  .job-count,.job-number{font-size:11px}
  .lane-title,.flow-legend{gap:7px}
  .pages{gap:0}
}
@media(max-width:720px){
  .map-content{--layout:minmax(0,30%) minmax(0,27%) minmax(0,43%);padding:0 10px}
  .flow-page .exp-head{gap:12px}
  .flow-actions{width:100%}
  .switcher{flex:1}
  .switcher button{flex:1;padding-inline:7px}
  .scorebar{padding:9px 0}
  .counter{display:grid;grid-template-columns:auto auto;gap:0 3px;align-items:baseline;justify-content:center}
  .counter span{grid-column:1/-1;font-size:11px}
  .counter b{font-size:18px;margin-left:0}
  .counter small{font-size:11px}
  .map-body{height:clamp(465px,59dvh,550px)}
  .playback .map-body{height:clamp(380px,44dvh,555px)}
  .flow-page .tour{padding:2px 5px;font-size:10px;gap:3px}
  .flow-page .tour i{height:5px;width:5px}
  .lane-head{height:38px}
  .lane-title strong{font-size:12px}
  .lane-title small,.pass-caption,.slot-heading,.hub span,.flow-page .square:is([aria-label=全屏],[aria-label=Fullscreen]){display:none}
  .lane-title:has(.pages) strong,.lane-title:has(.clear) strong{display:none}
  .lane-title:nth-child(3){grid-column:3}
  .flow-page .job-node{display:flex;gap:1px 3px;flex-wrap:wrap;align-content:center;justify-content:space-between;padding:3px 6px}
  .job-number,.job-count{font-size:10px}
  .job-name{order:3;width:100%;font-size:10px}
  .flow-page .host-node{display:block;padding:3px 6px}
  .host-node .connector,.job-node .connector{top:calc(50% - 4px)}
  .hostname{display:flex;gap:3px;justify-content:space-between;align-items:center}
  .hostname small{margin:0;font-size:9px}
  .hostname b{font-size:10px}
  .cards{margin-top:3px;gap:2px}
  .cards span{height:17px;border-radius:3px;font-size:9px}
  .hub{width:90%}
  .flow-legend{padding:10px 0;gap:5px 10px}
  .flow-legend span,.explanation,.footnote{font-size:11px}
  .flow-legend i{width:8px;height:8px}
  .inspector{padding:12px}
  .inspector-main{gap:5px}
  .inspector-main strong{font-size:12px}
  .destination{font-size:11px}
  .inspector-main a{font-size:11px}
  .player{gap:4px;font-size:10px}
}
.flow-page .demo-size{color:var(--blue);border-bottom:1px dashed currentColor;font-size:12px;margin-left:6px}
.playback .fleet{height:clamp(430px,calc(100dvh - 416px),840px)}
.flow-legend{padding:0 2%;border-top:var(--rule)}
.flow-page .layers button{padding:0 11px}
.switcher button[aria-pressed=true]{background:var(--teal);color:var(--node)}
.flow-page .counter:nth-child(2) b{color:var(--blue)}
.flow-page .counter:nth-child(4) b{color:var(--amber)}
.flow-page{--teal:#008472;--blue:#165adb;--grid:#e9f4ff;--grid-halo:#b4ebfe;--dot:#91b8ed;--core:#133f88}
:global(html:not(.dark) .flow-page .map-shell){background:linear-gradient(112deg,#fff,#f3f9ff);box-shadow:0 8px 35px #305b9414;border-color:#c9dcf1}
:global(html:not(.dark) .flow-page .job-node){border-left:3px solid var(--tone);box-shadow:0 3px 10px #477bc11a}
:global(html:not(.dark) .flow-page .host-node){box-shadow:0 3px 10px #477bc120}
.flow-legend [data-state=free] i{background:var(--node)}
@media(max-width:720px){
  .flow-actions{gap:4px}
  .playback .fleet{height:clamp(500px,62dvh,725px)}
  .flow-page .layers{flex:0 0 auto}
  .switcher button,.flow-page .layers button{padding:0 6px;font-size:12px}
  .flow-legend{padding:8px 10px}
}
[data-state=unverified]{--tone:var(--slate)}
.host-node.offline{background:var(--raised);border-style:dashed;color:var(--mute)}
.archive{display:flex;align-items:center;justify-content:space-between;padding:7px 2%;font-size:12px;color:var(--mute);border-top:var(--rule)}
.archive button{color:var(--blue)}
.decision{overflow-wrap:anywhere}
@media(max-width:720px){.archive{font-size:11px}.flow-legend{gap:5px 9px}.flow-byline{flex-wrap:wrap}}
</style>
