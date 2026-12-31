<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { isAxiosError } from 'axios'
import AppLayout from '@/layouts/AppLayout.vue'
import { listOps, startOps, states, types, type Task } from '@/api/stagingOps'

const limited = import.meta.env.VITE_STAGING_OPS_LIMITED === 'true'
const unavailable = (k: Task['kind']) => limited && (k === 'LOGS' || k === 'CONTAINERS')
const roles = { backend: '后端', gateway: '网关' }
const containers = ['已创建','运行中','已暂停','重启中','移除中','已退出','已终止']
const checks = ['未配置','启动中','健康','异常']
const kind = ref<Task['kind']>('ALL')
const minutes = ref(15)
const rows = ref<Task[]>([])
const focus = ref('')
const selected = computed(() => rows.value.find(t => t.id === focus.value) ?? rows.value[0])
const data = computed(() => selected.value?.metrics ?? {})
const loading = ref(false)
const sending = ref(false)
const ready = ref(false)
const error = ref('')
const active = (t?: Task) => t?.status === 'QUEUED' || t?.status === 'RUNNING'
const busy = computed(() => active(rows.value[0]))
const includes = (k: Task['kind']) => selected.value?.kind === 'ALL' || selected.value?.kind === k
const time = (ms: number) => new Date(ms).toLocaleString('zh-CN', { hour12: false })
const gib = (mib: number) => (mib / 1024).toFixed(1)
const used = (total: number, free: number) => Math.round(100 * (total - free) / total)
let timer: number | undefined
let disposed = false
function schedule() {
  window.clearTimeout(timer)
  if (!disposed && busy.value) timer = window.setTimeout(refresh, 2500)
}
async function refresh() {
  if (loading.value || sending.value) return
  loading.value = true
  try {
    rows.value = await listOps()
    ready.value = true
    error.value = ''
  } catch (e) {
    const code = isAxiosError(e) ? e.response?.status : 0
    if (code === 401 || code === 403) rows.value = []
    ready.value = false
    error.value = code === 404 ? '当前环境未启用巡检。' : '无法获取最新进度，请刷新重试。'
  } finally {
    loading.value = false
    schedule()
  }
}
async function submit() {
  if (unavailable(kind.value) || !ready.value || busy.value || sending.value || loading.value) return
  sending.value = true
  try {
    const task = await startOps(kind.value, minutes.value)
    rows.value = [task, ...rows.value].slice(0,100)
    focus.value = task.id
    error.value = ''
  } catch (e) {
    const code = isAxiosError(e) ? e.response?.status : 0
    error.value = code === 409 ? '已有任务执行中，请稍后刷新。' : code === 429
      ? '两次下发至少间隔 10 秒。' : '下发状态待确认，请刷新历史后再试。'
    if (code !== 429) ready.value = false
  } finally {
    sending.value = false
    schedule()
  }
}
onMounted(refresh)
onUnmounted(() => { disposed = true; window.clearTimeout(timer) })
</script>

<template>
  <AppLayout>
    <main class="ops">
      <RouterLink to="/me">‹ 管理员工具</RouterLink>
      <header><div><p class="eyebrow">STAGING / READ ONLY</p><h1>预发布巡检</h1></div>
        <el-button :loading="loading" :disabled="sending" @click="refresh">刷新记录</el-button>
      </header>
      <p v-if="limited">无特权采集 · 可查看共享宿主机资源和预发布服务健康。未接入只读监控源，Docker 状态、重启次数和日志计数不可用。综合巡检仅返回可用指标。</p>
      <p v-else>资源数据来自共享宿主机。容器状态、重启次数和日志摘要仅覆盖预发布后端与网关。日志仅提供分类计数。</p>
      <section class="controls">
        <label>巡检任务<select v-model="kind"><option v-for="(v,k) in types" :key="k" :value="k" :disabled="unavailable(k)">{{ v }}{{ unavailable(k) ? '（不可用）' : '' }}</option></select></label>
        <label v-if="!limited && (kind === 'ALL' || kind === 'LOGS')">日志范围<select v-model="minutes"><option v-for="min in [5,15,60]" :key="min" :value="min">近 {{ min }} 分钟</option></select></label>
        <el-button type="primary" :disabled="!ready || loading || busy" :loading="sending" @click="submit">{{ busy ? '任务进行中' : '下发巡检' }}</el-button>
      </section>
      <el-alert v-if="error" type="warning" :closable="false" :title="error" />
      <div class="layout">
        <section class="history"><h2>我的记录</h2>
          <p v-if="!rows.length">{{ ready ? '暂无记录，选择任务后下发。' : '等待连接' }}</p>
          <button v-for="row in rows" :key="row.id" :aria-pressed="row.id === selected?.id" @click="focus = row.id">
            <b>{{ types[row.kind] }}</b><small>{{ states[row.status] }}</small><time>{{ time(row.created) }}</time>
          </button>
        </section>
        <section v-if="selected" aria-live="polite">
          <header><h2>{{ types[selected.kind] }}</h2>
            <el-tag :type="active(selected) ? 'primary' : selected.status === 'SUCCEEDED' ? 'success' : 'warning'">{{ states[selected.status] }}</el-tag>
          </header>
          <p class="meta">#{{ selected.id.slice(0,8) }} · 更新于 {{ time(selected.changed) }}</p>
          <p v-if="active(selected)">{{ selected.status === 'QUEUED' ? '等待服务器领取任务' : '正在读取并汇总指标' }}，90 秒后超时。</p>
          <p v-else-if="selected.status === 'PARTIAL'">部分数据不可用。缺失项不计为零，请检查监控源和采集时间。</p>
          <p v-else-if="selected.status !== 'SUCCEEDED'">未取得有效结果，请检查采集器状态后重新下发。</p>
          <template v-if="Object.keys(data).length">
            <article v-if="includes('RESOURCES')"><h3>宿主机资源</h3>
              <div v-if="data.cores !== undefined" class="metrics">
                <div><small>CPU · {{ data.cores }} 核</small><strong>{{ data.cpuPct }}%</strong></div>
                <div><small>1 分钟负载</small><strong>{{ (data.load100 / 100).toFixed(2) }}</strong></div>
                <div><small>内存使用</small><strong>{{ used(data.memMiB, data.availableMiB) }}%</strong>可用 {{ gib(data.availableMiB) }} / {{ gib(data.memMiB) }} GiB</div>
                <div><small>根分区使用</small><strong>{{ used(data.diskMiB, data.freeMiB) }}%</strong>可用 {{ gib(data.freeMiB) }} / {{ gib(data.diskMiB) }} GiB</div>
              </div><p v-else>资源不可用</p>
            </article>
            <article v-if="includes('HEALTH')"><h3>网关 → 后端健康接口</h3>
              <p v-if="data.up !== undefined"><el-tag :type="data.up ? 'success' : 'danger'">{{ data.up ? '正常' : '异常' }}</el-tag>　HTTP {{ data.http }} · {{ data.latencyMs }} ms</p>
              <p v-else>健康数据不可用</p>
            </article>
            <article v-if="includes('CONTAINERS')"><h3>Docker 容器</h3>
              <p v-for="(v,k) in roles" :key="k"><b>{{ v }}</b> ·
                <template v-if="data[k+'State'] !== undefined">{{ containers[data[k+'State']] }} · 重启 {{ data[k+'Restarts'] }} 次 · 健康检查{{ checks[data[k+'Health']] }}</template>
                <template v-else>不可用</template>
              </p>
            </article>
            <article v-if="includes('LOGS')"><h3>近 {{ selected.minutes }} 分钟日志</h3>
              <small>每个容器最多统计最近 500 行。同一行可计入多类，不显示原文。</small>
              <p v-for="(v,k) in roles" :key="k"><b>{{ v }}</b> ·
                <template v-if="data[k+'Lines'] !== undefined">{{ data[k+'Lines'] }} 行{{ data[k+'Limited'] ? '（已截断）' : '' }} · 错误 {{ data[k+'Errors'] }} · 告警 {{ data[k+'Warnings'] }} · 超时 {{ data[k+'Timeouts'] }} · 5xx {{ data[k+'ServerErrors'] }}</template>
                <template v-else>不可用</template>
              </p>
            </article>
          </template>
        </section>
      </div>
    </main>
  </AppLayout>
</template>

<style scoped>
.ops { max-width: 1060px; margin: auto; padding: 20px 12px 64px; color: var(--el-text-color-primary); }
header,.controls { display:flex; align-items:center; justify-content:space-between; gap:16px; flex-wrap:wrap; }
h1,h2,h3,p { margin: 8px 0; }
h2 { font-size:18px; } h3 { font-size:15px; }
p { font-size:14px; line-height:1.7; }
.meta,small,time { color:var(--el-text-color-secondary); font-size:12px; }
section { background:var(--el-bg-color); border:1px solid var(--el-border-color-light); border-radius:16px; padding:18px; min-width:0; }
.controls { margin:18px 0; align-items:end; justify-content:start; }
.controls label { display:grid; gap:6px; font-size:13px; flex:1 1 155px; }
select { color:inherit; background:var(--el-bg-color); border:1px solid var(--el-border-color); border-radius:8px; padding:10px; width:100%; }
.controls .el-button { height:40px; }
.layout,.metrics { display:grid; grid-template-columns: 280px minmax(0,1fr); gap:16px; margin-top:14px; align-items:start; }
.history { max-height:640px; overflow:auto; }
.history button { width:100%; text-align:left; background:none; color:inherit; padding:12px; cursor:pointer; border:1px solid transparent; border-radius:10px; }
.history button[aria-pressed=true] { background:var(--el-color-primary-light-9); border-color:var(--el-color-primary-light-5); }
.history small { float:right; } time { display:block; margin-top:6px; }
article { border-top:1px solid var(--el-border-color-lighter); margin-top:14px; padding-top:8px; }
.metrics { grid-template-columns:repeat(2,minmax(0,1fr)); font-size:12px; }
.metrics div { padding:12px; border-radius:10px; background:var(--el-fill-color-light); }
strong { font-size:22px; display:block; margin:6px 0; }
@media (max-width:760px) { .layout { grid-template-columns:1fr; } .history { max-height:190px; } .metrics { gap:8px; } }
</style>
