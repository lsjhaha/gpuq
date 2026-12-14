<template>
  <span class="scope-option">
    <span class="scope-name" :title="name">{{ name }}</span>
    <span v-if="running" class="marker running" :title="activity.running ? uiText('GPUQ 运行中的阶段数') : uiText('来自最新外部进度快照')">
      <i aria-hidden="true"/>{{ activity.running ? uiText('运行中') + ' ' + activity.running : uiText('运行中（外部）') }}
    </span>
    <span v-if="queued" class="marker queued" :title="activity.queued ? uiText('GPUQ 排队中的阶段数') : uiText('来自最新外部进度快照')">
      <Clock aria-hidden="true"/>{{ activity.queued ? uiText('待调度') + ' ' + activity.queued : uiText('排队中（外部）') }}
    </span>
    <span v-if="!running && !queued && activity.unfinished" class="marker">{{ uiText('未完成') }}</span>
    <span v-else-if="!running && !queued && activity.completed" class="marker">
      <Check aria-hidden="true"/>{{ uiText('已完成') }}
    </span>
  </span>
</template>

<script setup lang="ts">
import {uiText} from '@/stores/i18n'
import { computed } from 'vue'
import { Check, Clock } from '@element-plus/icons-vue'

const props = defineProps<{ name: string, activity: Record<string, number> }>()
const running = computed(() => props.activity.running || props.activity.snapshot_running)
const queued = computed(() => props.activity.queued || props.activity.snapshot_queued)
</script>

<style scoped>
.scope-option { display:flex; gap:10px; align-items:center; width:100%; font-size:13px }
.scope-name { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.marker { display:inline-flex; align-items:center; gap:4px; color:var(--mute); flex:none;
  font-size:12px; font-weight:500; font-variant-numeric:tabular-nums; white-space:nowrap }
.marker svg { width:13px; height:13px }
.running { color:var(--green) }
.running i { width:7px; height:7px; border-radius:50%; background:currentColor }
.queued { color:#915609 }
html.dark .queued { color:#ffcd80 }
</style>
