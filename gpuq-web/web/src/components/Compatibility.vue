<template>
  <section class="compat">
    <div class="heading"><b>{{ uiText('调度诊断') }}</b>
      <button @click="check(true)" :disabled="busy">{{busy?uiText('检查中…'):uiText('核验范围内的路径和环境')}}</button>
    </div>
    <p>{{message||uiText('当前硬件快照 · 点击核验会只读检查工作目录、已声明输入、输出路径及 Conda 环境。最终启动前仍会复核卡位。')}}</p>
    <div class="scroller" v-if="hosts.length">
      <table><thead><tr><th>{{ uiText('服务器') }}</th><th>{{ uiText('匹配') }}</th><th>{{ uiText('空闲卡号') }}</th><th>{{ uiText('最长连续') }}</th><th>{{ uiText('申请') }}</th><th>{{ uiText('检查结果') }}</th></tr></thead>
      <tbody><tr v-for="h in hosts" :key="h.server" :class="{verified:h.ready}">
        <td :title="h.cwd">{{h.server}}</td><td>{{h.matched}}</td><td>{{h.free.join(', ')||'—'}}</td>
        <td>{{h.contiguous}}</td><td>{{h.required}}</td><td>{{systemMessage(h.reason)}}</td>
      </tr></tbody></table>
    </div>
  </section>
</template>
<script setup lang="ts">
import {uiText, systemMessage, localeTag} from '@/stores/i18n'
import axios from 'axios'
import {ref,onMounted} from 'vue'
const props=defineProps<{id:number}>()
const busy=ref(false),message=ref(''),hosts=ref<any[]>([])
async function check(probe:boolean){
  busy.value=true
  try{
    const {data}=await axios.post('/api/v2/ops/compatibility',{job_id:props.id,probe},{timeout:60000})
    hosts.value=data.servers
    message.value=probe?uiText('核验通过 · ')+(data.compatible.join(localeTag.value==='en'?', ':'、')||uiText('暂无'))+uiText('　当前满足卡组 · ')+(data.ready.join(localeTag.value==='en'?', ':'、')||uiText('暂无')):''
  }catch{message.value=uiText('检查暂不可用，请稍后再试。')}
  finally{busy.value=false}
}
onMounted(()=>check(false))
</script>
<style scoped>
.compat{padding:14px 18px;background:var(--surface);border:1px solid var(--line);border-radius:8px;margin:12px 0;color:var(--ink)}
.heading{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
button{background:var(--raised);border:1px solid var(--line);color:var(--accent);cursor:pointer;padding:6px 9px;border-radius:6px}
p,table,button{font-size:13px}p{color:var(--mute)}.scroller{overflow:auto}table{width:100%;text-align:left;white-space:nowrap;border-collapse:collapse}
td,th{border-top:1px solid var(--line);padding:5px 10px}.verified{color:var(--accent);font-weight:600}
</style>
