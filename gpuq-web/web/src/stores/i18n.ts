import { computed, ref, watch } from 'vue'
import english from '../locales/en.json'
import chinese from '../locales/zh-CN.json'

type Language = 'en' | 'zh'
const storageKey = 'gpuq.v2.language'
const messages: Record<Language, Record<string, string>> = { en: english, zh: chinese }

function initialLanguage(): Language {
  try {
    const saved = localStorage.getItem(storageKey) ?? localStorage.getItem('gpuq.v2.board-language')
    if (saved === 'en' || saved === 'zh') return saved
  } catch { /* Storage can be disabled. */ }
  return 'en'
}

export const language = ref<Language>(initialLanguage())
export const localeTag = computed(() => language.value === 'zh' ? 'zh-CN' : 'en')

// Only call this for application copy. Experiment identities and log contents
// are shared with the CLI and retain their original spelling in both locales.
export function uiText(source: string | null | undefined, ...values: unknown[]): string {
  if (!source) return ''
  const dictionary = messages[language.value]
  const template = Object.prototype.hasOwnProperty.call(dictionary, source) ? dictionary[source] : source
  return values.length ? template.replace(/\{(\d+)\}/g, (_, index) => String(values[Number(index)])) : template
}

watch(language, value => {
  document.documentElement.lang = localeTag.value
  document.title = 'GPUQ · ' + uiText('Schedule and experiments')
  try { localStorage.setItem(storageKey, value) } catch { /* Use the preference for this session. */ }
}, { immediate: true })


// Units used by the planner. Chinese counters are invariant.
const singular: Record<string, string> = { '项':'job', '台':'host', '轮':'round', '卡':'GPU', '张':'GPU', '个租约':'lease' }
export function unit(name: string, count: unknown) {
  return language.value === 'en' && Number(count) === 1 && singular[name] ? singular[name] : uiText(name)
}

// Scheduler diagnostics can contain hostnames and numeric values. Translate
// the known message formats and leave remote stderr and experiment notes intact.
export function systemMessage(source?: string): string {
  if (!source) return ''
  for (const prefix of ['条件所需的上游指标缺失：','分支条件未满足：','TensorBoard 读取待重试：']) {
    if (source.startsWith(prefix)) return uiText(prefix) + source.slice(prefix.length)
  }
  const batch = /^等待本批空位（上限 (\d+)）$/.exec(source)
  if (batch) return uiText('等待本批空位（上限 {0}）', batch[1])
  const held = /^(.*) 同类失败 (\d+) 次，暂停释放新分支$/.exec(source)
  if (held) return uiText('{0} 同类失败 {1} 次，暂停释放新分支', held[1], held[2])
  const count = /^(\d+) 卡$/.exec(source)
  if (count) return count[1] === '1' ? uiText('1 卡') : count[1] + uiText(' 卡')
  for (const suffix of [' · 当前卡组不足',' · 续训文件未确认，停止自动重试']) {
    if (source.endsWith(suffix)) return uiText(source.slice(0,-suffix.length)) + uiText(suffix)
  }
  const capacity = /^Configuration cannot satisfy (\d+) GPU\(s\) on one server; at most (\d+) matching GPU\(s\) are configured$/.exec(source)
  if (capacity) return uiText('Needs {0} GPUs on one host; the largest eligible host has {1}.', capacity[1], capacity[2])
  const waiting = /^Waiting: (\d+) matching GPU\(s\) free across eligible hosts; at most (\d+) on one host; need (\d+) together$/.exec(source)
  if (waiting) return uiText('Free GPUs: {0} across eligible hosts, {1} on the largest available host. This job needs {2} on one host.', ...waiting.slice(1))
  const hold = /^Launch hold (\d+)\/(\d+)s$/.exec(source)
  if (hold) return uiText('Launch hold {0}/{1}s', hold[1], hold[2])
  if (source.startsWith('等待上游：')) return uiText('Waiting for upstream stages: {0}', source.slice(5))
  return uiText(source)
}
