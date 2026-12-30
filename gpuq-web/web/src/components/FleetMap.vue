<template>
  <section class="fleet">
    <aside class="rail">
      <div class="finder">
        <span>{{ uiText('GPU 作业') }} <b>{{matches.length}}</b></span>
        <button v-if="tourable" :aria-pressed="touring" @click="emit('tour')">{{touring?uiText('自动巡览'):uiText('恢复巡览')}}</button>
      </div>
      <label class="search"><el-icon><Search/></el-icon>
        <input type="search" :placeholder="uiText('作业名、编号或服务器')" :aria-label="uiText('查找作业或服务器')" v-model.trim="query" @keydown.enter="first"/>
      </label>
      <button v-if="filter" class="reset-filter" @click="emit('host',filter)">{{ uiText('仅看') }} {{filter}}　×</button>
      <div class="list" ref="list" @wheel.stop="touring&&emit('tour')">
        <button class="result" v-for="h in found" :key="h.server" @click="locate(h.server)">
          {{h.server}} <small>{{ uiText('定位 ↗') }}</small>
        </button>
        <button v-for="j in matches" :key="j.id" class="job" :data-state="j.action" :title="j.name"
          :aria-pressed="j.id===focus?.id" @click="pick(j)">
          <span><b>#{{j.id}}</b> {{j.reason==='window'?uiText('待规划'):uiText(labels[j.action])}}<small>{{j.count||j.gpus.length||'–'}} {{ unit('卡',j.count||j.gpus.length||'–') }}</small></span>
          <strong>{{j.name}}</strong>
        </button>
        <p v-if="!matches.length&&!found.length">{{ uiText('暂无匹配作业') }}</p>
      </div>
    </aside>
    <div class="viewport">
      <div class="tools">
        <span><i/>{{frame.hosts.length}} {{ unit('台',frame.hosts.length) }}<span v-if="downCount"> · {{downCount}} {{ uiText('台不可调度') }}</span></span>
        <div>
          <button class="pan" :aria-pressed="pan" @click="pan=!pan" :title="uiText('切换平移和旋转')" :aria-label="uiText('平移模式')"><el-icon><Rank/></el-icon></button>
          <button :aria-label="uiText('缩小')" @click="zoom(.8)"><el-icon><Minus/></el-icon></button>
          <button :aria-label="uiText('重置视角')" :title="uiText('重置视角')" class="percent" @click="reset">{{Math.round(camera.zoom*100)}}%</button>
          <button :aria-label="uiText('放大')" @click="zoom(1.25)"><el-icon><Plus/></el-icon></button>
          <button :aria-label="uiText('适应全图')" @click="reset" :title="uiText('适应全图')"><el-icon><Aim/></el-icon></button>
        </div>
      </div>
      <div :data-visible="scene?.hits.length" class="stage" ref="stage" :class="{pan}" tabindex="0" :aria-label="uiText('三维集群。方向键旋转，加减键缩放，Home 复位')"
        @wheel.prevent="wheel" @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="cancel"
        @pointerleave="hover=''" @contextmenu.prevent @keydown.self="key">
        <canvas ref="canvas" aria-hidden="true"/>
        <svg v-if="scene?.link" aria-hidden="true">
          <path :d="scene.link" :stroke="accent" stroke-width="7" opacity=".15"/>
          <path :d="scene.link" :stroke="accent" stroke-width="2.6"/>
          <path v-if="focus?.action!=='unverified'" class="pulse" :class="{still}" :d="scene.link" stroke="white" stroke-width="2.3" pathLength="100"/>
          <circle v-if="scene.to" :cx="scene.to[0]" :cy="scene.to[1]" r="4.5" :fill="accent" stroke="white" stroke-width="2"/>
        </svg>
        <div v-for="l in visible" :key="l.name" :style="{left:l.x+'px',top:l.y+'px'}" class="name" :class="{offline:l.offline,active:l.active,over:l.name===hover,candidate:l.candidate||filter===l.name}">
          {{l.name}}{{l.offline?' · '+statusText(hosts.get(l.name)!):''}}
        </div>
        <div v-if="!frame.hosts.length" class="empty">{{ uiText('暂无可调度服务器') }}</div>
      </div>
      <div class="readout" v-if="detail">
        <span><b>{{detail.server}}</b> {{model(detail)}} <em v-if="unavailable(detail)">{{statusText(detail)}} {{lastSeen(detail)}}</em><em v-else>{{ uiText('空闲') }} {{detail.available.length}} / {{detail.indices.length}}</em></span>
        <div class="lights">
          <span v-for="c in detail.indices.map(i=>slot(detail!,i,frame,focus))" :key="c.i" :title="c.title"
            :data-state="c.state" :class="{marked:c.marked,guard:c.reserved}">{{c.i}}</span>
        </div>
      </div>
      <div class="readout" v-else>{{ uiText('点击机柜查看 GPU 卡位') }}</div>
      <div class="hint" v-if="!detail||detail.indices.length<=8">{{ uiText('拖动旋转 · 滚轮缩放 · Shift + 拖动平移') }}</div>
    </div>
  </section>
</template>
<script setup lang="ts">
import {unit,uiText} from '@/stores/i18n'
import {computed,ref,shallowRef,watch,onMounted,onBeforeUnmount,nextTick} from 'vue'
import {Rank,Plus,Minus,Search,Aim} from '@element-plus/icons-vue'
import {type Frame,type Task,labels,model,slot,unavailable,lastSeen,statusText} from '@/stores/scheduleFlow'
import {theme} from '@/stores/theme'
import {initial,projectFleet,type Label} from './fleetScene'
const props=defineProps<{frame:Frame;focus?:Task;filter:string;still:boolean;tourable:boolean;touring:boolean}>()
const emit=defineEmits<{job:[j:Task];host:[name:string];tour:[];query:[text:string]}>()
const stage=ref<HTMLDivElement>(),canvas=ref<HTMLCanvasElement>(),list=ref<HTMLDivElement>()
const camera=ref(initial()),scene=shallowRef<ReturnType<typeof projectFleet>>()
const query=ref(''),pan=ref(false),hover=ref('')
watch(query,q=>{hover.value='';emit('query',q)})
const hosts=computed(()=>new Map(props.frame.hosts.map(h=>[h.server,h])))
const downCount=computed(()=>props.frame.hosts.filter(unavailable).length)
const all=computed(()=>props.frame.jobs.concat(props.frame.running))
const contains=(s:string)=>s.toLowerCase().includes(query.value.toLowerCase())
const matches=computed(()=>all.value.filter(j=>(!props.filter||j.server===props.filter||j.action==='wait'&&j.candidates?.includes(props.filter))&&
  (!query.value||contains('#'+j.id+' '+j.name+' '+j.server))))
const found=computed(()=>query.value?props.frame.hosts.filter(h=>contains(h.server)):[])
const linked=computed(()=>props.focus?.action==='wait'?'':props.focus?.server)
const detail=computed(()=>props.frame.hosts.find(h=>h.server===(hover.value||(!query.value&&props.filter)||linked.value)))
const accent=computed(()=>({unverified:'#8291a6',place:'#287aff',reserve:'#ff9f13',backfill:'#9754fc',running:theme.value==='dark'?'#24ffd3':'#009b87',wait:'#4979d5'})[props.focus?.action||'wait'])
const racks=computed(()=>{
  const assignments=new Map<string,Task[]>()
  for(const j of all.value){
    if(!j.server||j.action==='wait')continue
    if(!assignments.has(j.server))assignments.set(j.server,[])
    assignments.get(j.server)!.push(j)
  }
  const colors={unverified:'#aebacd',running:'#21ebc7',backfill:'#c187ff',reserve:'#ffb740',place:'#5d9dff',wait:'#a2acc0',free:'#e7f5ff',other:'#657894'}
  return props.frame.hosts.map(h=>{
    const jobs=assignments.get(h.server)||[]
    const cells=h.indices.map(i=>{
      const used=jobs.filter(j=>j.gpus.includes(i))
      const front=used.find(j=>j.action==='running')||used.find(j=>j.action!=='reserve')||used[0]
      return {color:colors[front?.action||(h.available.includes(i)?'free':'other')],
        marked:used.some(j=>j.id===props.focus?.id),guard:used.some(j=>j.action==='reserve')}
    })
    return {name:h.server,offline:unavailable(h),colors:cells.map(c=>c.color),guards:cells.map(c=>c.guard),marked:cells.map(c=>c.marked),
      active:h.server===linked.value,candidate:!linked.value&&!!props.focus?.candidates?.includes(h.server)}
  })
})
let redraw=0,w=0,h=0
function draw(){
  redraw=0
  if(!canvas.value||!stage.value)return
  w=stage.value.clientWidth;h=stage.value.clientHeight
  if(w<70||h<80)return
  scene.value=projectFleet(canvas.value,w,h,camera.value,racks.value,theme.value==='dark',accent.value)
}
function schedule(){if(!redraw)redraw=requestAnimationFrame(draw)}
const observer=new ResizeObserver(schedule)
onMounted(()=>{observer.observe(stage.value!);draw()})
onBeforeUnmount(()=>{observer.disconnect();cancelAnimationFrame(redraw)})
watch([racks,theme,accent],schedule)
watch(()=>props.focus?.id,async()=>{
  await nextTick()
  if(!list.value||query.value)return
  const el=list.value.querySelector<HTMLElement>('[aria-pressed=true]')
  if(el&&(el.offsetTop<list.value.scrollTop||el.offsetTop+el.offsetHeight>list.value.scrollTop+list.value.clientHeight))
    list.value.scrollTop=el.offsetTop-list.value.clientHeight*.35
})
const visible=computed(()=>{
  const out:Label[]=[]
  const priority=(l:Label)=>l.name===hover.value?3:l.active||l.name===props.filter?2:0
  const items=scene.value?.labels.slice().sort((a,b)=>priority(b)-priority(a))||[]
  for(const l of items){
    if(l.x<0||l.x>w||l.y<0||l.y>h+8||(!priority(l)&&l.width<(racks.value.length>18?115:73)))continue
    if(!priority(l)&&scene.value?.hits.some(r=>r.name!==l.name&&Math.abs(l.x-r.x)<r.rx+24&&Math.abs(l.y+10-r.y)<r.ry+6))continue
    const x=Math.max(49,Math.min(w-49,l.x)),y=Math.min(l.y,h-24)
    if(!out.some(p=>Math.abs(p.x-x)<94&&Math.abs(p.y-y)<24))out.push({...l,x,y})
  }
  return out
})
function reset(){camera.value=initial();hover.value='';schedule()}
function adjust(dx:number,dy:number){
  const a=camera.value
  a.x=Math.max(-w*a.zoom*.64,Math.min(w*a.zoom*.64,a.x+dx))
  a.y=Math.max(-h*a.zoom*.72,Math.min(h*a.zoom*.72,a.y+dy))
  schedule()
}
function zoom(factor:number,x=w/2,y=h/2){
  const a=camera.value,k=Math.max(.6,Math.min(8,a.zoom*factor))/a.zoom
  a.zoom*=k
  adjust((x-w/2-a.x)*(1-k),(y-h/2+9-a.y)*(1-k))
  hover.value=''
}
function wheel(e:WheelEvent){
  const rect=stage.value!.getBoundingClientRect()
  zoom(Math.exp(-Math.max(-240,Math.min(240,e.deltaY*(e.deltaMode?16:1)))*.0015),e.clientX-rect.left,e.clientY-rect.top)
}
function center(name:string,force=false){
  const item=scene.value?.centres.get(name)
  if(!item)return
  const [x,y]=item
  if(force||x<36||x>w-36||y<70||y>h-90)adjust(w/2-x,h/2-y)
}
function locate(name:string){
  query.value='';hover.value=''
  if(props.filter!==name)emit('host',name)
  const a=camera.value
  if(a.zoom<2&&racks.value.length>18)a.zoom=2
  a.x=a.y=0;draw();center(name,true)
}
function pick(j:Task){
  emit('job',j)
  if(!j.server||j.action==='wait')return
  center(j.server)
}
function first(){if(found.value.length)locate(found.value[0].server);else if(matches.value.length)pick(matches.value[0])}
function key(e:KeyboardEvent){
  const a=camera.value
  switch(e.key){
    case 'Home':reset();break
    case '+':case '=':zoom(1.25);break
    case '-':zoom(.8);break
    case 'ArrowLeft':case 'ArrowRight':a.yaw+=e.key==='ArrowLeft'?-.1:.1;break
    case 'ArrowUp':case 'ArrowDown':a.pitch=Math.max(.36,Math.min(1.26,a.pitch+(e.key==='ArrowUp'?.08:-.08)));break
    default:return
  }
  e.preventDefault();schedule()
}
type XY={x:number;y:number}
const pointers=new Map<number,XY>()
let start:XY={x:0,y:0},drag=false,panning=false
const gap=()=>{const [a,b]=[...pointers.values()];return Math.hypot(a.x-b.x,a.y-b.y)}
function hit(e:PointerEvent){
  const rect=stage.value!.getBoundingClientRect()
  const x=e.clientX-rect.left,y=e.clientY-rect.top
  const label=visible.value.find(l=>Math.abs(x-l.x)<Math.min(50,10+l.name.length*4)&&y>=l.y&&y<=l.y+21)
  return label?.name||scene.value?.hits.slice().reverse().find(r=>Math.abs(x-r.x)<r.rx&&Math.abs(y-r.y)<r.ry)?.name||''
}
function down(e:PointerEvent){
  stage.value!.setPointerCapture(e.pointerId)
  start={x:e.clientX,y:e.clientY}
  pointers.set(e.pointerId,start);drag=pointers.size>1;panning=pan.value||e.shiftKey||e.button!==0
}
function move(e:PointerEvent){
  const prev=pointers.get(e.pointerId)
  if(!prev){if(e.pointerType==='mouse')hover.value=hit(e);return}
  if(!drag&&Math.hypot(start.x-e.clientX,start.y-e.clientY)<4)return
  drag=true;hover.value=''
  const distance=pointers.size===2?gap():0
  pointers.set(e.pointerId,{x:e.clientX,y:e.clientY})
  const dx=e.clientX-prev.x,dy=e.clientY-prev.y
  if(distance){zoom(gap()/distance);adjust(dx/2,dy/2)}
  else if(panning)adjust(dx,dy)
  else{
    camera.value.yaw+=dx*.006
    camera.value.pitch=Math.max(.36,Math.min(1.26,camera.value.pitch-dy*.005))
    schedule()
  }
}
function up(e:PointerEvent){
  pointers.delete(e.pointerId)
  if(!drag&&e.button===0){
    const name=hit(e)
    if(name||props.filter)emit('host',name||props.filter)
  }
}
function cancel(e:PointerEvent){pointers.delete(e.pointerId)}
</script>
<style scoped>
.fleet{display:grid;grid-template-columns:clamp(210px,22%,315px) minmax(0,1fr);height:clamp(470px,calc(100dvh - 370px),900px);--glass:#ffffffeb;--stroke:#bdd6f1;--primary:#125ccc;--text:#153661;--dim:#42618b;--shadow:0 4px 14px #1c4ba719}
:global(html.dark .fleet){--glass:#152a3df0;--stroke:#30516a;--text:#e2f4ff;--dim:#afc6da;--primary:#5de2ed;--shadow:0 5px 15px #04152344}
button,input{font:inherit;background:none;border:none;color:inherit;padding:0;min-width:0}
button{cursor:pointer}
.rail{display:flex;flex-direction:column;padding:14px 10px 0;background:var(--glass);color:var(--text);border-right:1px solid var(--stroke);min-height:0;gap:9px}
.finder,.job span,.search,.tools,.tools>div,.readout,.lights,.result{display:flex;align-items:center}
.finder,.result{justify-content:space-between;gap:5px;padding:0 5px}
.finder{font-weight:650;font-size:14px}
.finder b{color:var(--primary);margin-left:3px}
.finder button{font-size:11px;color:var(--primary);font-weight:550}
.finder button[aria-pressed=true]:before,.tools i:first-child:not(.el-icon){content:"";display:inline-block;border-radius:50%;background:var(--teal);width:7px;height:7px;margin-right:6px}
.search{gap:7px;border:1px solid var(--stroke);padding:7px 9px;font-size:12px;border-radius:7px;color:var(--dim)}
.search:focus-within{border-color:var(--primary)}
.search input{outline:none;flex:1}
.search input::placeholder{color:var(--dim)}
.list{flex:1;overflow:auto;scrollbar-width:thin;position:relative;overscroll-behavior:contain;font-size:13px}
[data-state=running]{--tone:var(--teal)}
[data-state=reserve]{--tone:var(--amber)}
[data-state=backfill]{--tone:var(--purple)}
[data-state=place]{--tone:var(--blue)}
[data-state=wait],[data-state=unverified]{--tone:var(--slate)}
.job,.result{width:100%;border-radius:8px;padding:9px;text-align:left;border:1px solid transparent}
.job{display:block;overflow:hidden}
.job span{gap:8px;font-size:11px;color:var(--dim);margin-bottom:4px}
.job small{margin-left:auto;font-size:11px}
.job strong{display:block;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;font-weight:550;font-size:13px}
.job b{font:650 12px var(--mono);color:var(--tone)}
.job:hover,.result:hover,.tools button:hover,.tools button[aria-pressed=true]{background:color-mix(in srgb,var(--primary) 12%,transparent)}
.job[aria-pressed=true]{background:color-mix(in srgb,var(--tone) 11%,transparent);border-color:color-mix(in srgb,var(--tone) 55%,transparent);box-shadow:inset 3px 0 var(--tone)}
.result,.reset-filter{font-weight:600;color:var(--primary);font-size:12px;overflow-wrap:anywhere}
.viewport{position:relative;min-width:0;color:var(--text);isolation:isolate;background:radial-gradient(ellipse at 53% 46%,#fcffff 2%,#d6eeff 62%,#ccdfff),#d6eeff}
:global(html.dark .viewport){background:radial-gradient(ellipse at 53% 46%,#173a55,#0b1c2d 74%,#081425)}
.stage{position:absolute;inset:0;overflow:hidden;touch-action:none;cursor:grab;user-select:none;outline-offset:-2px}
.stage.pan{cursor:move}
.stage:active{cursor:grabbing}
.stage canvas,.stage svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;fill:none}
.pulse{stroke-dasharray:8 92;animation:send 1.6s linear infinite;stroke-linecap:round}
.pulse.still{animation-play-state:paused}
@keyframes send{to{stroke-dashoffset:-100}}
.tools{position:absolute;left:14px;right:14px;top:12px;justify-content:space-between;pointer-events:none;font-size:13px;font-weight:650;z-index:1}
.tools>div,.name,.readout{background:var(--glass);border:1px solid var(--stroke);box-shadow:var(--shadow);border-radius:9px}
.tools>span,.hint{padding:5px 9px;background:var(--glass);border-radius:7px;box-shadow:var(--shadow)}
.tools>div{pointer-events:auto;padding:3px}
.tools button{height:28px;width:30px;display:grid;place-items:center;font-size:16px;color:var(--primary);border-radius:6px}
.tools .percent{font:600 12px var(--mono);width:51px;color:var(--text)}
.name{position:absolute;transform:translateX(-50%);font:650 12px/20px var(--mono);padding:0 7px;border-radius:5px;pointer-events:none;white-space:nowrap;max-width:102px;overflow:hidden;text-overflow:ellipsis}
.name.offline{background:#ecf0f5;color:#51627a;border-color:#91a0b5}
.name.candidate{border:1px dashed var(--primary);color:var(--primary)}
.name.active,.name.over{color:white;border-color:white;background:#145bcc;z-index:1}
.readout{position:absolute;pointer-events:none;bottom:12px;left:14px;max-width:calc(100% - 28px);padding:9px 12px;gap:10px;font-size:12px;flex-wrap:wrap;color:var(--dim);box-sizing:border-box}
.readout b{font:650 14px var(--mono);color:var(--text);margin-right:5px;overflow-wrap:anywhere}
.readout em{font-style:normal;margin-left:7px}
.lights{gap:4px;flex-wrap:wrap}
.lights span{display:grid;place-items:center;width:23px;height:24px;border-radius:5px;font:650 12px var(--mono);color:var(--tone);border:1px solid currentColor;background:color-mix(in srgb,var(--tone) 10%,transparent)}
.lights span.marked{background:var(--tone);color:var(--node)}
.lights span.guard{box-shadow:inset 0 -3px #f79f0b}
.lights [data-state=free]{color:var(--dim);background:none;border-style:dashed}
.lights [data-state=other]{color:var(--dim);background:var(--faint);border-color:transparent}
.hint,.empty{position:absolute;right:14px;bottom:16px;font-size:11px;color:var(--dim);pointer-events:none}
.empty{top:18%;left:0;text-align:center;font-size:14px}
@media(max-width:1370px){.hint{display:none}}
@media(max-width:820px){
  .fleet{grid-template-columns:minmax(0,1fr);grid-template-rows:minmax(0,1fr) 177px;height:clamp(535px,71dvh,740px)}
  .viewport{grid-row:1}
  .rail{border-right:none;border-top:1px solid var(--stroke);display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-rows:auto auto 1fr;padding:8px;gap:4px}
  .list{grid-column:1/-1;grid-row:3}
  .finder{gap:8px;font-size:12px}
  .tools{top:6px;left:8px;right:8px;font-size:11px}
  .tools button{width:23px;height:23px}
  .tools .percent{width:40px;font-size:11px}
  .name{font-size:10px;line-height:17px;padding:0 4px}
  .readout{left:6px;bottom:6px;padding:5px 8px;gap:5px;max-width:calc(100% - 12px);font-size:10px}
  .readout b{font-size:11px}
  .lights span{width:17px;height:17px;font-size:10px}
  .lights{gap:2px}
}
</style>
