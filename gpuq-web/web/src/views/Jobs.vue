<template>
  <div class="jobs-page">
    <header class="pool-header">
      <div><h2>{{ uiText('作业池') }}</h2><span class="page-subtitle">{{ rawJobs.length }} {{ uiText('个作业 ·') }} {{ statusCount('running') }} {{ uiText('个运行中 ·') }} {{ statusCount('queued') }} {{ uiText('个待调度') }} · {{ statusCount('paused') }} {{ uiText('个暂停') }}</span></div>
      <div class="hero-actions">
        <el-button @click="showTagManager = true"><el-icon><PriceTag /></el-icon>{{ uiText('管理标签') }}</el-button>
        <el-button type="primary" @click="showAdd = true"><el-icon><Plus /></el-icon>{{ uiText('新建作业') }}</el-button>
      </div>
    </header>

    <SchedulePanel/>
    <QueueOverview/>

    <!-- Toolbar: search + filters -->
    <div class="toolbar">
      <div class="toolbar-left">
        <!-- Quick status pills -->
        <div class="status-pills">
          <button
            v-for="s in statusOptions" :key="s.value"
            class="status-pill"
            :aria-pressed="multiStatus === s.value"
            :class="[`pill-${s.value || 'all'}`, { active: multiStatus === s.value }]"
            @click="multiStatus = s.value"
          >
            {{ s.label }}
            <span v-if="s.count != null" class="pill-count">{{ s.count }}</span>
          </button>
        </div>
      </div>
      <div class="toolbar-right">
        <el-input
          v-model="searchText"
          :placeholder="uiText('搜索名称、命令或描述')"
          clearable
          size="small"
          style="width: 260px"
          @input="onSearchInput"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-select v-model="filterServer" :placeholder="uiText('服务器')" clearable size="small" style="width: 130px">
          <el-option v-for="s in serverNames" :key="s" :label="s" :value="s" />
        </el-select>
        <el-select v-model="filterTag" :placeholder="uiText('标签')" clearable size="small" style="width: 140px">
          <el-option v-for="t in allTags" :key="t.name" :label="t.name" :value="t.name">
            <span style="display:flex;align-items:center;gap:6px">
              <span class="tag-dot" :style="{ background: t.color }"></span>
              {{ t.name }}
            </span>
          </el-option>
        </el-select>
        <el-select v-model="sortField" size="small" style="width: 140px">
          <el-option label="ID" value="id" />
          <el-option :label="uiText('创建时间')" value="created_at" />
          <el-option :label="uiText('开始时间')" value="started_at" />
          <el-option :label="uiText('优先级')" value="priority" />
          <el-option :label="uiText('作业名称')" value="name" />
          <el-option :label="uiText('服务器')" value="server_name" />
        </el-select>
        <el-button class="icon-soft" size="small" @click="toggleOrder" :title="sortOrder === 'asc' ? uiText('Ascending') : uiText('Descending')">
          <el-icon v-if="sortOrder === 'asc'"><SortUp /></el-icon>
          <el-icon v-else><SortDown /></el-icon>
        </el-button>
        <span class="history-note">{{ uiText('全部活动作业与最近 50 条历史') }}</span>
      </div>
    </div>

    <div v-if="refreshError" role="status" class="pool-error">{{ uiText('刷新失败，将自动重试') }}</div>
    <div class="table-card" v-loading="loading">
      <table class="job-table">
        <thead>
          <tr>
            <th v-for="col in columns" :key="col.key" :class="col.key" scope="col"
                :aria-sort="sortField === col.key ? (sortOrder === 'asc' ? 'ascending' : 'descending') : undefined">
              <button v-if="col.sort" class="column-sort" @click="sortBy(col.key)">
                {{ col.label }} <span aria-hidden="true">{{ sortField === col.key ? (sortOrder === 'asc' ? '↑' : '↓') : '↕' }}</span>
              </button>
              <template v-else>{{ col.label }}</template>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in jobs" :key="row.id">
            <td class="id"><router-link :to="'/jobs/'+row.id">{{ row.id }}</router-link></td>
            <td class="name">
              <router-link class="job-name clip" :to="'/jobs/'+row.id" :title="row.name">{{ row.name }}</router-link>
              <code class="subline clip" :title="row.command">{{ row.command }}</code>
              <div v-if="row.tags?.length" class="tag-list">
                <el-tag v-for="t in row.tags" :key="t.id" :color="t.color" size="small" effect="dark"
                  class="job-tag" @click="filterTag = t.name">{{ t.name }}</el-tag>
              </div>
            </td>
            <td class="status">
              <span class="status-badge" :class="'badge-'+displayStatus(row)">{{ statusOptions.find(s => s.value === displayStatus(row))?.label || row.status }}</span>
            </td>
            <td class="server_name">
              <span class="clip" :title="row.assigned_server || row.server_name">{{ row.assigned_server || row.server_name || uiText('自动选机') }}</span>
              <span class="subline clip" :title="hostScope(row)">{{ scopeLabel(row) }}</span>
            </td>
            <td class="activity">
              <span class="clip" :title="device(row)">{{ device(row) }}</span>
              <el-tooltip v-if="displayStatus(row) === 'queued' && row.wait_reason" placement="top" :content="waitDetails(row.wait_reason)">
                <span class="subline clip wait-chip" :class="'wait-'+row.wait_reason.status">{{ systemMessage(row.wait_reason.message) }}</span>
              </el-tooltip>
              <template v-else-if="row.status === 'running' && !row.cpu_only">
                <span v-if="hasSample(row)" class="gpu-meter" :title="sampleTitle(row)">
                  <span class="track"><i :style="{width: row.activity.gpu_util+'%'}"/></span>
                  {{ row.activity.gpu_util }}%
                </span>
                <span v-else class="subline">{{ uiText('暂无采样') }}</span>
              </template>
            </td>
            <td class="priority">
              <span class="clip" :title="row.queue">{{ row.queue }}</span>
              <span class="subline">{{ uiText('优先级') }} {{ row.priority }}</span>
            </td>
            <td class="started_at" :title="row.started_at ? uiText('开始时间')+' · '+formatTime(row.started_at, true) : ''">
              {{ runtime(row) }}
              <span v-if="row.started_at" class="subline">{{ formatTime(row.started_at) }}</span>
            </td>
            <td class="pool-actions">
              <div class="action-row">
                <router-link :to="'/jobs/'+row.id">{{ uiText('详情') }}</router-link>
                <el-dropdown trigger="click">
                  <button class="more" :aria-label="uiText('操作')+' #'+row.id">•••</button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item v-if="displayStatus(row) === 'queued'" @click="handleStart(row)">{{ uiText('启动') }}</el-dropdown-item>
                      <el-dropdown-item v-if="displayStatus(row) === 'queued'" @click="handlePause(row)">{{ uiText('暂停') }}</el-dropdown-item>
                      <el-dropdown-item v-if="row.paused" @click="handleResume(row)">{{ uiText('恢复') }}</el-dropdown-item>
                      <el-dropdown-item v-if="['failed','lost','completed','completed_with_warnings','canceled'].includes(row.status)" @click="handleRetry(row)">{{ uiText('重试') }}</el-dropdown-item>
                      <el-dropdown-item v-if="['queued','running'].includes(row.status)" @click="handleStop(row)">{{ uiText('停止') }}</el-dropdown-item>
                      <el-dropdown-item v-if="row.status !== 'running'" @click="handleDelete(row)">{{ uiText('删除') }}</el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <el-empty v-if="!loading && !jobs.length" :description="uiText('暂无作业')"/>
    </div>


    <!-- Add Job Dialog -->
    <el-dialog v-model="showAdd" :title="uiText('新建作业')" width="620px">
      <el-form :model="form" label-width="120px">
        <el-form-item :label="uiText('Name')" required>
          <el-input v-model="form.name" :placeholder="uiText('experiment name')" />
        </el-form-item>
        <el-form-item :label="uiText('Description')">
          <el-input v-model="form.description" type="textarea" :rows="2" :placeholder="uiText('What is this job training? Describe the experiment goal...')" />
        </el-form-item>
        <el-form-item :label="uiText('Tags')">
          <div style="display:flex;flex-direction:column;gap:6px;width:100%">
            <el-select
              v-model="form.tags"
              multiple
              filterable
              allow-create
              default-first-option
              :placeholder="uiText('Select or type new tags')"
              style="width:100%"
            >
              <el-option v-for="t in allTags" :key="t.id" :label="t.name" :value="t.name">
                <span style="display:flex;align-items:center;gap:6px">
                  <span class="tag-dot" :style="{ background: t.color }"></span>
                  {{ t.name }}
                </span>
              </el-option>
            </el-select>
          </div>
        </el-form-item>
        <el-form-item :label="uiText('Placement')">
          <el-segmented v-model="form.placement_mode" :options="placementOptions" />
        </el-form-item>
        <el-form-item :label="uiText('Server')" required v-if="form.placement_mode === 'pinned'">
          <el-select v-model="form.server_name" :placeholder="uiText('Select server')" style="width:100%">
            <el-option v-for="s in servers" :key="s.name" :label="`${s.name} (${s.host})`" :value="s.name" />
          </el-select>
        </el-form-item>
        <el-form-item :label="uiText('CPU only')" v-if="form.placement_mode === 'pinned'">
          <el-switch v-model="form.cpu_only" />
        </el-form-item>
        <el-form-item :label="uiText('Command')" required>
          <el-input v-model="form.command" type="textarea" :rows="3" placeholder="bash train.sh" />
        </el-form-item>
        <el-form-item :label="uiText('Working Dir')" required>
          <el-input v-model="form.cwd" placeholder="/shared/projects/..." />
        </el-form-item>
        <el-form-item :label="uiText('Conda Env')">
          <el-input v-model="form.conda_env" :placeholder="uiText('env name (optional)')" />
        </el-form-item>
        <el-form-item :label="uiText('Conda source')" v-if="form.conda_env && form.placement_mode === 'auto' && form.conda_policy !== 'none'">
          <el-select v-model="form.conda_source_server" clearable :placeholder="uiText('Required when same-name environments differ')" style="width:100%">
            <el-option v-for="s in servers" :key="s.name" :label="s.name" :value="s.name" />
          </el-select>
        </el-form-item>
        <el-form-item :label="uiText('GPU indices')" required v-if="form.placement_mode === 'pinned' && !form.cpu_only">
          <el-input v-model="form.gpus" :placeholder="uiText('0,1,2,3 or all')" />
        </el-form-item>
        <template v-else>
          <el-form-item :label="uiText('GPU count')" required>
            <el-input-number v-model="form.gpu_count" :min="1" :max="16" />
          </el-form-item>
          <el-form-item :label="uiText('GPU type')">
            <el-input v-model="form.gpu_type" :placeholder="uiText('A100, A40, or empty')" />
          </el-form-item>
          <el-form-item :label="uiText('Min memory MB')">
            <el-input-number v-model="form.min_gpu_memory_mb" :min="0" :step="1024" />
          </el-form-item>
          <el-form-item :label="uiText('Allowed servers')">
            <el-input v-model="form.allowed_servers" :placeholder="uiText('必填：允许的服务器，用逗号分隔')" />
          </el-form-item>
          <el-form-item :label="uiText('Excluded servers')">
            <el-input v-model="form.excluded_servers" :placeholder="uiText('comma-separated')" />
          </el-form-item>
          <el-form-item :label="uiText('Contiguous')">
            <el-switch v-model="form.require_contiguous" />
          </el-form-item>
        </template>
        <el-form-item :label="uiText('Conda policy')">
          <el-select v-model="form.conda_policy" style="width:100%">
            <el-option :label="uiText('Require existing')" value="existing" />
            <el-option :label="uiText('Auto migrate')" value="auto_migrate" />
            <el-option :label="uiText('No environment check')" value="none" />
          </el-select>
        </el-form-item>
        <el-form-item :label="uiText('Verify imports')" v-if="form.conda_policy === 'auto_migrate'">
          <el-input v-model="form.verify_imports" placeholder="torch,transformers" />
        </el-form-item>
        <el-form-item :label="uiText('Queue')">
          <el-input v-model="form.queue" placeholder="default" />
        </el-form-item>
        <el-form-item :label="uiText('I/O Resource')">
          <el-input v-model="form.io_resource" :placeholder="uiText('可选，例如 den-dataset')" />
        </el-form-item>
        <el-form-item :label="uiText('Priority')">
          <el-input-number v-model="form.priority" :min="-100" :max="100" />
        </el-form-item>
        <el-form-item :label="uiText('Scheduled')">
          <el-input v-model="form.scheduled_after" :placeholder="uiText('留空=立即; +2h; 2026-01-01 08:00')" />
        </el-form-item>
        <el-divider content-position="left">{{ uiText('高级选项 (留空=使用全局配置)') }}</el-divider>
        <div class="advanced-hint">
          <b>{{ uiText('并行策略：') }}</b>{{ uiText('普通任务仍按 gpuq 逻辑锁互斥；勾选软重叠后，该任务运行时不阻塞其它任务。 手动 Start 可选择忽略已有任务的逻辑锁，但仍会检查实时显存和利用率阈值。') }}
        </div>
        <el-form-item :label="uiText('Soft Overlap')">
          <el-switch
            v-model="form.soft_gpu_overlap"
            :active-text="uiText('运行时不占用调度锁')"
            :inactive-text="uiText('普通互斥')"
          />
        </el-form-item>
        <el-form-item :label="uiText('Launch Hold (s)')">
          <el-input-number v-model="form.launch_hold_s" :min="0" :max="3600" :step="30" placeholder="0" />
        </el-form-item>
        <el-form-item :label="uiText('Idle Util %')">
          <el-input-number v-model="form.idle_util_threshold" :min="0" :max="100" placeholder="5" />
        </el-form-item>
        <el-form-item :label="uiText('Idle Mem MB')">
          <el-input-number v-model="form.idle_mem_threshold_mb" :min="0" :max="50000" :step="500" placeholder="2000" />
        </el-form-item>
        <el-form-item :label="uiText('Idle Streak')">
          <el-input-number v-model="form.idle_streak_required" :min="1" :max="20" placeholder="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAdd = false">{{ uiText('Cancel') }}</el-button>
        <el-button type="primary" @click="handleAddJob" :loading="saving">{{ uiText('Add') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showStart" :title="uiText('Start Job Now')" width="560px" class="start-dialog">
      <div class="start-summary" v-if="startTarget">
        <div class="start-icon"><el-icon><VideoPlay /></el-icon></div>
        <div>
          <div><b>#{{ startTarget.id }}</b> {{ startTarget.name }}</div>
          <div class="muted">{{ uiText('Server') }} {{ startTarget.server_name }} · {{ startTarget.cpu_only ? uiText('CPU only') : `GPUs ${startTarget.gpus || 'invalid'}` }}</div>
        </div>
      </div>
      <el-form :model="startForm" label-width="160px">
        <el-form-item :label="uiText('Ignore GPUQ lock')">
          <el-switch
            v-model="startForm.force_overlap"
            :active-text="uiText('allow overlap')"
            :inactive-text="uiText('respect lock')"
          />
        </el-form-item>
        <el-form-item :label="uiText('Soft overlap marker')">
          <el-switch
            v-model="startForm.soft_gpu_overlap"
            :active-text="uiText('this job won\'t block later jobs')"
            :inactive-text="uiText('normal')"
          />
        </el-form-item>
        <el-form-item :label="uiText('Admission mode')">
          <el-switch
            v-model="startForm.ignore_gpu_util"
            :active-text="uiText('memory only')"
            :inactive-text="uiText('util + memory')"
          />
        </el-form-item>
        <el-form-item :label="uiText('Max GPU util %')">
          <el-input-number v-model="startForm.idle_util_threshold" :min="0" :max="100" :disabled="startForm.ignore_gpu_util" />
        </el-form-item>
        <el-form-item :label="uiText('Max GPU mem MB')">
          <el-input-number v-model="startForm.idle_mem_threshold_mb" :min="0" :max="80000" :step="500" />
        </el-form-item>
      </el-form>
      <div class="advanced-hint">
        {{ uiText('Start Now 可以绕过 gpuq 的“已有任务声明占卡”锁。打开 memory only 时，后端只按实时显存阈值放行，适合已有轻量进程占用低显存但 GPU util 偏高的情况。') }}
      </div>
      <template #footer>
        <el-button @click="showStart = false">{{ uiText('Cancel') }}</el-button>
        <el-button type="success" @click="confirmStart" :loading="starting">{{ uiText('Start') }}</el-button>
      </template>
    </el-dialog>

    <!-- Tag Manager Dialog -->
    <el-dialog v-model="showTagManager" :title="uiText('Manage Tags')" width="600px">
      <div style="margin-bottom: 16px">
        <el-button type="primary" size="small" @click="showNewTag = true">
          <el-icon style="margin-right:4px"><Plus /></el-icon> {{ uiText('New Tag') }}
        </el-button>
      </div>

      <!-- New tag form (inline) -->
      <div v-if="showNewTag" class="tag-form-inline">
        <el-input v-model="newTag.name" :placeholder="uiText('Tag name')" size="small" style="width: 120px" />
        <el-input v-model="newTag.description" :placeholder="uiText('Describe what this tag represents...')" size="small" style="flex:1" />
        <el-color-picker v-model="newTag.color" size="small" />
        <el-button type="primary" size="small" @click="handleCreateTag">{{ uiText('Save') }}</el-button>
        <el-button size="small" @click="showNewTag = false">{{ uiText('Cancel') }}</el-button>
      </div>

      <el-table :data="allTags" size="small" style="margin-top: 8px">
        <el-table-column :label="uiText('Color')" width="50">
          <template #default="{ row }">
            <span class="tag-dot-lg" :style="{ background: row.color }"></span>
          </template>
        </el-table-column>
        <el-table-column prop="name" :label="uiText('Name')" width="120" />
        <el-table-column prop="description" :label="uiText('Description')" min-width="200">
          <template #default="{ row }">
            <el-input
              v-if="editingTagId === row.id"
              v-model="editingTagDesc"
              size="small"
              @keyup.enter="saveTagEdit(row)"
              @blur="saveTagEdit(row)"
            />
            <span v-else class="tag-desc-text" @click="startTagEdit(row)">{{ row.description || uiText('(click to add description)') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="uiText('Jobs')" width="60">
          <template #default="{ row }">
            <span class="tag-job-count">{{ getTagJobCount(row.name) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="" width="80">
          <template #default="{ row }">
            <el-color-picker v-model="row.color" size="small" @change="saveTagColor(row)" />
          </template>
        </el-table-column>
        <el-table-column label="" width="50">
          <template #default="{ row }">
            <el-button size="small" text type="danger" @click="handleDeleteTag(row)"><el-icon><Delete /></el-icon></el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import {systemMessage,uiText,localeTag} from '@/stores/i18n'
import SchedulePanel from '@/components/SchedulePanel.vue'
import QueueOverview from '@/components/QueueOverview.vue'
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { fetchJobs, addJob, cancelJob, retryJob, deleteJob, fetchServers, fetchTags, createTag, updateTag, deleteTag, startJob, pauseJob, resumeJob, stopJob } from '@/stores/api'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute } from 'vue-router'
import axios from 'axios'

const servers = ref<any[]>([])
const allTags = ref<any[]>([])
const loading = ref(false)
const showAdd = ref(false)
const saving = ref(false)
const showTagManager = ref(false)
const showNewTag = ref(false)
const editingTagId = ref<number | null>(null)
const editingTagDesc = ref('')
const showStart = ref(false)
const starting = ref(false)
const startTarget = ref<any | null>(null)
const startForm = ref({
  force_overlap: true,
  soft_gpu_overlap: false,
  ignore_gpu_util: true,
  idle_util_threshold: 20,
  idle_mem_threshold_mb: 10000,
})
const admissionPolicy = ref({
  admission_force_overlap: false,
  admission_ignore_gpu_util: false,
  admission_idle_util_threshold: 5,
  admission_idle_mem_threshold_mb: 2000,
  admission_idle_streak_required: 3,
})

// Filters
const route = useRoute()
const multiStatus = ref(typeof route.query.status === 'string' ? route.query.status : '')
const filterServer = ref('')
const filterTag = ref('')
const searchText = ref('')
let searchTimer: any = null

// Sort
const sortField = ref('id')
const sortOrder = ref<'asc' | 'desc'>('desc')

const serverNames = computed(() => servers.value.map((s: any) => s.name))

function displayStatus(row:any){return row.paused?'paused':row.status}
const statusOptions = computed(() => {
  const counts: Record<string, number> = {}
  for (const j of rawJobs.value) {
    counts[displayStatus(j)] = (counts[displayStatus(j)] || 0) + 1
  }
  return [
    { label: uiText('全部'), value: '', count: rawJobs.value.length },
    { label: uiText('待调度'), value: 'queued', count: counts['queued'] || 0 },
    { label: uiText('已暂停'), value: 'paused', count: counts['paused'] || 0 },
    { label: uiText('运行中'), value: 'running', count: counts['running'] || 0 },
    { label: uiText('已完成'), value: 'completed', count: counts['completed'] || 0 },
    { label: uiText('完成有警告'), value: 'completed_with_warnings', count: counts['completed_with_warnings'] || 0 },
    { label: uiText('失败'), value: 'failed', count: counts['failed'] || 0 },
    { label: uiText('失联'), value: 'lost', count: counts['lost'] || 0 },
    { label: uiText('已取消'), value: 'canceled', count: counts['canceled'] || 0 },
  ]
})

const defaultForm = () => ({
  name: '', server_name: '', command: '', cwd: '', conda_env: '', gpus: '', queue: 'default', io_resource: '', priority: 0,
  placement_mode: 'auto', gpu_count: 1, cpu_only: false, gpu_type: '', min_gpu_memory_mb: 0,
  allowed_servers: '', excluded_servers: '', require_contiguous: false,
  conda_policy: 'existing', conda_source_server: '', verify_imports: '',
  description: '', notes: '', tags: [] as string[], soft_gpu_overlap: false,
  scheduled_after: '', launch_hold_s: undefined as number | undefined,
  idle_util_threshold: undefined as number | undefined,
  idle_mem_threshold_mb: undefined as number | undefined,
  idle_streak_required: undefined as number | undefined,
})
const form = ref(defaultForm())
function hostScope(row:any){
 if(row.placement_mode!=='auto')return uiText('只允许一台 · ')+(row.requested_server||row.server_name)
 let names=row.allowed_servers
 if(typeof names==='string'){try{names=JSON.parse(names)}catch{names=names.split(',')}}
 return names?.length?(names.length===1?uiText('只允许一台'):uiText('可选 ')+names.length+uiText(' 台'))+' · '+names.join('、'):uiText('全部主机（受排除条件限制）')
}
const placementOptions = computed(() => [
  { label: uiText('Auto select'), value: 'auto' },
  { label: uiText('Pin server'), value: 'pinned' },
])

const newTag = ref({ name: '', description: '', color: '#58a6ff' })

const columns = computed(() => [
  {key:'id', label:'ID', sort:true},
  {key:'name', label:uiText('作业名称'), sort:true},
  {key:'status', label:uiText('状态')},
  {key:'server_name', label:uiText('主机'), sort:true},
  {key:'activity', label:uiText('设备与活动')},
  {key:'priority', label:uiText('队列与优先级'), sort:true},
  {key:'started_at', label:uiText('用时与开始时间'), sort:true},
  {key:'pool-actions', label:uiText('操作')},
])

const rawJobs = ref<any[]>([])
const refreshError = ref(false)
let generation = 0
let refreshing = false
let refreshTimer: ReturnType<typeof setInterval>
const jobs = computed(() => {
  const selected = rawJobs.value.filter(row => !multiStatus.value || displayStatus(row) === multiStatus.value)
  const field = sortField.value
  const direction = sortOrder.value === 'asc' ? 1 : -1
  return selected.sort((a,b) => {
    const left = a[field] ?? '', right = b[field] ?? ''
    const cmp = typeof left === 'number' ? left - right : left.localeCompare(right, undefined, {numeric:true})
    return direction * (cmp || a.id - b.id)
  })
})

// Recent history is bounded separately so finished jobs never crowd out long runs.
async function activeJobs(params: Record<string,string>, ticket: number) {
  const rows = []
  let cursor: number | undefined
  do {
    const {data} = await fetchJobs({...params, status:'running,queued', limit:200, envelope:1, cursor})
    rows.push(...data.items)
    cursor = data.next_cursor
  } while (cursor && ticket === generation)
  return rows
}

async function load(background = false) {
  if (background && (refreshing || document.hidden)) return
  const ticket = ++generation
  refreshing = true
  loading.value = !rawJobs.value.length && !background
  const params: Record<string,string> = {sort:'id', order:'desc'}
  if (filterServer.value) params.server = filterServer.value
  if (filterTag.value) params.tag = filterTag.value
  if (searchText.value) params.search = searchText.value
  try {
    const [active, history] = await Promise.all([
      activeJobs(params, ticket),
      fetchJobs({...params, status:'completed,completed_with_warnings,failed,lost,canceled', limit:50, include_wait:0}),
    ])
    if (generation !== ticket) return
    const rows = new Map<number,any>()
    for (const job of [...active,...history.data]) rows.set(job.id,job)
    rawJobs.value = [...rows.values()]
    refreshError.value = false
  } catch {
    if (generation === ticket) refreshError.value = true
  } finally {
    if (generation === ticket) {
      loading.value = false
      refreshing = false
    }
  }
}

function onSearchInput() {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(load, 300)
}

function toggleOrder() {
  sortOrder.value = sortOrder.value === 'asc' ? 'desc' : 'asc'
}

function sortBy(field: string) {
  if (sortField.value === field) toggleOrder()
  else {
    sortField.value = field
    sortOrder.value = 'asc'
  }
}

function device(row: any) {
  if (row.cpu_only) return uiText('仅 CPU')
  const ids = row.assigned_gpus || row.gpus
  return ids ? 'GPU ' + ids : uiText('{0} auto', row.gpu_count)
}

function hasSample(row: any) {
  const value = row.activity?.gpu_util
  return Number.isFinite(value) && value >= 0 && value <= 100
}

function sampleTitle(row: any) {
  const sampled = row.activity?.gpu_sample_at
  return uiText('整卡利用率，多卡取最高值，共卡时包含其他进程') + (sampled ? ' · ' + formatTime(sampled, true) : '')
}

// The API serializes naive UTC datetimes as ISO strings without Z.
function timestamp(value: string) {
  return new Date(/[Zz]|[+-]\d\d:?\d\d$/.test(value) ? value : value+'Z')
}

function formatTime(t: string, full = false) {
  const date = timestamp(t)
  if (full) return date.toLocaleString(localeTag.value)
  const pad = (value: number) => String(value).padStart(2,'0')
  return pad(date.getMonth()+1)+'-'+pad(date.getDate())+' '+pad(date.getHours())+':'+pad(date.getMinutes())
}

function runtime(row: any) {
  if (!row.started_at) return '—'
  const seconds = row.activity?.runtime_seconds ?? (row.finished_at
    ? (timestamp(row.finished_at).getTime() - timestamp(row.started_at).getTime()) / 1000 : null)
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '—'
  const s = Math.floor(seconds)
  if (s < 60) return s + 's'
  if (s < 3600) return Math.floor(s/60) + 'm ' + s%60 + 's'
  if (s < 86400) return Math.floor(s/3600) + 'h ' + Math.floor(s/60)%60 + 'm'
  return Math.floor(s/86400) + 'd ' + Math.floor(s/3600)%24 + 'h'
}

function scopeLabel(row: any) {
  if (row.placement_mode !== 'auto') return uiText('指定主机')
  return hostScope(row).split(' · ')[0]
}

function getTagJobCount(tagName: string) {
  return rawJobs.value.filter((j: any) => j.tags?.some((t: any) => t.name === tagName)).length
}

function statusCount(status: string) {
  return rawJobs.value.filter((j: any) => displayStatus(j) === status).length
}

function waitDetails(reason: any) {
  if (!reason) return ''
  const details = Array.isArray(reason.details) && reason.details.length ? reason.details.map(systemMessage).join('; ') : systemMessage(reason.message)
  const th = reason.thresholds
    ? `\nthresholds: util<=${reason.thresholds.util}%, mem<=${reason.thresholds.mem_mb}MB, streak=${reason.thresholds.streak}`
    : ''
  return `${details || ''}${th}`
}

async function loadServers() {
  const res = await fetchServers()
  servers.value = res.data
}

async function loadTags() {
  try {
    const res = await fetchTags()
    allTags.value = res.data
  } catch { /* ignore */ }
}

async function loadAdmissionPolicy() {
  try {
    const res = await axios.get('/api/settings')
    admissionPolicy.value = {
      admission_force_overlap: !!res.data.admission_force_overlap,
      admission_ignore_gpu_util: !!res.data.admission_ignore_gpu_util,
      admission_idle_util_threshold: res.data.admission_idle_util_threshold ?? 5,
      admission_idle_mem_threshold_mb: res.data.admission_idle_mem_threshold_mb ?? 2000,
      admission_idle_streak_required: res.data.admission_idle_streak_required ?? 3,
    }
  } catch { /* keep defaults */ }
}

async function handleAddJob() {
  saving.value = true
  try {
    const payload: any = { ...form.value }
    if (payload.placement_mode === 'auto') {
      if (!String(payload.allowed_servers || '').trim()) { ElMessage.warning(uiText('请明确填写允许的服务器')); return }
      payload.server_name = ''
      payload.gpus = ''
      payload.cpu_only = false
    } else if (payload.cpu_only) {
      payload.gpus = ''
      payload.gpu_count = 0
    }
    if (payload.soft_gpu_overlap) {
      payload.notes = `${payload.notes || ''}\nsoft_gpu_overlap=1`.trim()
    }
    delete payload.soft_gpu_overlap
    await addJob(payload)
    ElMessage.success(uiText('Job added'))
    showAdd.value = false
    form.value = defaultForm()
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Add failed'))
  } finally {
    saving.value = false
  }
}

function handleStart(row: any) {
  startTarget.value = row
  startForm.value = {
    force_overlap: admissionPolicy.value.admission_force_overlap,
    soft_gpu_overlap: false,
    ignore_gpu_util: admissionPolicy.value.admission_ignore_gpu_util,
    idle_util_threshold: admissionPolicy.value.admission_idle_util_threshold,
    idle_mem_threshold_mb: admissionPolicy.value.admission_idle_mem_threshold_mb,
  }
  showStart.value = true
}

async function confirmStart() {
  if (!startTarget.value) return
  starting.value = true
  try {
    const res = await startJob(startTarget.value.id, startForm.value)
    ElMessage.success(res.data.message || uiText('Job {0} started', startTarget.value.id))
    showStart.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.message || e.response?.data?.error || uiText('Start rejected'))
  } finally {
    starting.value = false
  }
}

async function handlePause(row: any) {
  try {
    await pauseJob(row.id)
    ElMessage.success(uiText('Job {0} paused', row.id))
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Pause failed'))
  }
}

async function handleResume(row: any) {
  try {
    await resumeJob(row.id)
    ElMessage.success(uiText('Job {0} resumed', row.id))
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Resume failed'))
  }
}

async function handleCancel(row: any) {
  try {
    await cancelJob(row.id)
    ElMessage.success(uiText('Job {0} canceled', row.id))
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Cancel failed'))
  }
}

async function handleStop(row: any) {
  try {
    await ElMessageBox.confirm(uiText('Stop job {0}? Running jobs will have their screen session terminated.', row.id), uiText('Confirm'))
    await stopJob(row.id)
    ElMessage.success(uiText('Job {0} stopped', row.id))
    load()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error(e.response?.data?.error || uiText('Stop failed'))
  }
}

async function handleRetry(row: any) {
  try {
    await retryJob(row.id)
    ElMessage.success(uiText('Job {0} requeued', row.id))
    load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Retry failed'))
  }
}

async function handleDelete(row: any) {
  try {
    await ElMessageBox.confirm(uiText('Delete job {0}?', row.id), uiText('Confirm'))
    await deleteJob(row.id)
    ElMessage.success(uiText('Deleted'))
    load()
  } catch {}
}

// Tag management
async function handleCreateTag() {
  if (!newTag.value.name.trim()) { ElMessage.warning(uiText('Tag name required')); return }
  try {
    await createTag(newTag.value)
    ElMessage.success(uiText('Tag created'))
    newTag.value = { name: '', description: '', color: '#58a6ff' }
    showNewTag.value = false
    loadTags()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.error || uiText('Create failed'))
  }
}

function startTagEdit(tag: any) {
  editingTagId.value = tag.id
  editingTagDesc.value = tag.description || ''
}

async function saveTagEdit(tag: any) {
  if (editingTagId.value !== tag.id) return
  try {
    await updateTag(tag.id, { description: editingTagDesc.value })
    tag.description = editingTagDesc.value
  } catch (e: any) {
    ElMessage.error(uiText('Update failed'))
  }
  editingTagId.value = null
}

async function saveTagColor(tag: any) {
  try {
    await updateTag(tag.id, { color: tag.color })
  } catch { ElMessage.error(uiText('Update failed')) }
}

async function handleDeleteTag(tag: any) {
  try {
    await ElMessageBox.confirm(uiText('Delete tag "{0}"?', tag.name), uiText('Confirm'))
    await deleteTag(tag.id)
    ElMessage.success(uiText('Tag deleted'))
    loadTags()
  } catch {}
}

function refreshVisible() { if (!document.hidden) load(true) }
watch([filterServer, filterTag], () => load())
onMounted(() => {
  load(); loadServers(); loadTags(); loadAdmissionPolicy()
  refreshTimer = setInterval(refreshVisible, 10000)
  document.addEventListener('visibilitychange', refreshVisible)
})
onBeforeUnmount(() => {
  generation++
  clearInterval(refreshTimer)
  clearTimeout(searchTimer)
  document.removeEventListener('visibilitychange', refreshVisible)
})
</script>

<style scoped>
.jobs-page {
  position: relative;
}

.pool-header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:20px}
.pool-header h2{margin:0;font-size:clamp(24px,2.1vw,32px);line-height:1.24;letter-spacing:-.035em}
.page-subtitle{display:block;margin-top:5px;font-size:13px;color:var(--mute)}
.hero-actions,.toolbar-right,.status-pills{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.hero-actions .el-button{margin:0}.hero-actions .el-icon{margin-right:6px}
.toolbar{padding:0;margin:0 0 14px;overflow:hidden}
.toolbar-left,.toolbar-right{padding:12px 14px}
.toolbar-left{border-bottom:1px solid var(--line)}
.status-pills{gap:4px}.status-pill{display:inline-flex;align-items:center;gap:6px;padding:5px 9px;border:1px solid transparent;border-radius:5px;background:transparent;color:var(--mute);font-size:13px;cursor:pointer}
.status-pill:hover,.status-pill.active{color:var(--accent);background:var(--raised);border-color:var(--line)}
.pill-count{min-width:17px;text-align:center;font:11px/17px var(--mono);background:var(--raised);border-radius:4px}
.history-note{margin-left:auto;font-size:12px;color:var(--mute)}
.pool-error{margin:8px 0;color:var(--el-color-danger)}
.table-card{container-type:inline-size;overflow:hidden}
.job-table{border-collapse:collapse;table-layout:fixed;width:100%;font-size:13px;font-variant-numeric:tabular-nums}
.job-table th,.job-table td{padding:10px;text-align:left;vertical-align:middle}
.job-table th{background:var(--raised);color:var(--mute);font-weight:600;white-space:nowrap}
.job-table td{border-top:1px solid var(--line);overflow-wrap:anywhere}
.job-table tbody tr:hover{background:color-mix(in srgb,var(--raised) 60%,transparent)}
.job-table a{color:var(--accent);text-decoration:none}
.job-table a:hover{text-decoration:underline}
.job-table .id{width:66px;padding-left:14px}
.job-table .status{width:120px}
.job-table .server_name{width:12%}
.job-table .activity{width:15%}
.job-table .priority{width:11%}
.job-table .started_at{width:132px}
.job-table .pool-actions{width:119px;text-align:right;padding-right:14px}
.column-sort,.more{border:0;color:inherit;background:transparent;font:inherit;cursor:pointer;padding:0}
.column-sort span{color:var(--mute);font-weight:400}
.column-sort:hover,.column-sort:hover span,.column-sort:focus-visible{color:var(--accent)}
.clip{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.job-table .job-name{color:var(--ink);font-weight:600;font-size:14px}
.subline,.gpu-meter{display:block;font-size:12px;color:var(--mute);margin-top:3px}
code.subline{font-family:var(--mono)}
.gpu-meter{display:flex;align-items:center;gap:9px;max-width:146px;font-family:var(--mono)}
.track{flex:1;max-width:92px;min-width:30px;height:5px;border-radius:4px;background:var(--line);overflow:hidden}
.track i{display:block;height:100%;border-radius:inherit;background:var(--accent)}
.action-row{display:flex;white-space:nowrap;overflow-wrap:normal;justify-content:flex-end;align-items:center;gap:8px}
.more{padding:5px 6px;font-size:11px;letter-spacing:1px;border-radius:4px;color:var(--mute)}
.more:hover,.more[aria-expanded=true]{background:var(--raised);color:var(--accent)}
.job-table .tag-list{margin-top:3px}
.job-table .job-tag{max-width:100%;overflow:hidden}
.wait-chip{cursor:help}
.wait-blocked{color:var(--el-color-danger)}
.wait-ready{color:var(--green)}
@container (max-width:1090px){
  .job-table td,.job-table th{padding-inline:6px}
  .job-table .status{width:112px}
  .job-table .id{width:61px}
  .job-table .started_at{width:126px}
  .job-table .pool-actions{width:110px}
}
@container (max-width:960px){
  .job-table,.job-table tbody{display:block}
  .job-table thead{display:none}
  .job-table tr{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px 16px;padding:14px;border-bottom:1px solid var(--line)}
  .job-table tr:last-child{border-bottom:none}
  .job-table tr td[class]{padding:0;border:0;min-width:0;width:auto}
  .job-table .name{grid-column:1/-1;grid-row:2}
  .job-table .status{grid-column:2/4}
  .job-table .pool-actions{grid-column:4}
  .job-table .server_name,.job-table .activity,.job-table .priority,.job-table .started_at{grid-row:3}
}
@container (max-width:560px){
  .job-table tr{grid-template-columns:repeat(2,minmax(0,1fr));column-gap:12px}
  .job-table .id{grid-row:1;grid-column:1;align-self:center}
  .job-table .status{grid-row:1;grid-column:1/-1;align-self:center;margin-inline:48px 102px}
  .job-table .status-badge{padding-inline:5px;font-size:12px}
  .job-table .pool-actions{grid-row:1;grid-column:2}
  .job-table .priority,.job-table .started_at{grid-row:4}
}
.status-badge {
  overflow-wrap: normal;
  word-break: normal;
  display: inline-block;
  padding: 2px 7px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 650;
}
.badge-queued { background: #fef3c7; color: #92400e; }
.badge-running { background: #dcfce7; color: #166534; }
.badge-completed { background: #dbeafe; color: #1e40af; }
.badge-completed_with_warnings { background: #fef3c7; color: #92400e; }
.badge-failed { background: #fee2e2; color: #991b1b; }
.badge-lost { background: #fee2e2; color: #991b1b; }
.badge-canceled { background: #f3f4f6; color: #6b7280; }

/* Tags in table */
.tag-list { display: flex; flex-wrap: wrap; gap: 3px; }
.job-tag { cursor: pointer; font-size: 11px !important; padding: 0 6px !important; height: 20px !important; line-height: 20px !important; border: none !important; }
.start-summary {
  display: flex;
  gap: 12px;
  align-items: center;
  padding: 14px;
  margin-bottom: 14px;
  border-radius: 8px;
  background: var(--raised);
  border: 1px solid var(--line);
}
.start-icon {
  width: 40px;
  height: 40px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  background: var(--accent);
  color: #fff;

}
.muted {
  margin-top: 3px;
  color: #64748b;
  font-size: 13px;
}
.advanced-hint {
  padding: 10px 12px;
  margin: 6px 0 14px;
  border-radius: 8px;
  background: #fff7ed;
  border: 1px solid #fed7aa;
  color: #7c2d12;
  line-height: 1.55;
  font-size: 13px;
}

.tag-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.tag-dot-lg { width: 14px; height: 14px; border-radius: 50%; display: inline-block; }

/* Tag manager */
.tag-form-inline { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
.tag-desc-text { color: #6b7280; font-size: 13px; cursor: pointer; }
.tag-desc-text:hover { color: #3b82f6; }
.tag-job-count { color: #6b7280; font-size: 13px; }

@media(max-width:760px){
  .pool-header{align-items:flex-start}.toolbar-right{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto}
  .toolbar-right :deep(.el-input),.toolbar-right :deep(.el-select){width:100%!important;min-width:0}
  .toolbar-right>:first-child{grid-column:1/-1}.toolbar-right>:nth-child(3){grid-column:2/-1}
  .toolbar-right>:nth-child(4){grid-column:1/3}.history-note{grid-column:1/-1;margin-left:0}
}
.badge-paused{background:var(--raised);color:var(--mute)}
</style>
