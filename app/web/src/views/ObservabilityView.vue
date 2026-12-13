<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import AppLayout from '@/layouts/AppLayout.vue'
import { apiClient } from '@/api/client'
import { basicHealthReachable, grafanaLandingUrl } from '@/utils/observabilityNavigation'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const grafanaUrl = computed(() => auth.user?.administrator
  ? grafanaLandingUrl(import.meta.env.VITE_PRP_OBSERVABILITY_GRAFANA_URL) : null)
const state = ref<'idle' | 'checking' | 'reachable' | 'unknown'>('idle')
const checkedAt = ref<string | null>(null)
let active: AbortController | null = null
async function refresh() {
  if (!auth.user?.administrator || active) return
  const controller = new AbortController()
  active = controller
  state.value = 'checking'
  checkedAt.value = null
  try {
    const response = await apiClient.get<unknown>('/health', { signal: controller.signal })
    if (controller.signal.aborted || !auth.user?.administrator) return
    state.value = basicHealthReachable(response.data) ? 'reachable' : 'unknown'
    checkedAt.value = new Date().toISOString()
  } catch {
    if (!controller.signal.aborted && auth.user?.administrator) {
      state.value = 'unknown'
      checkedAt.value = new Date().toISOString()
    }
  } finally {
    if (active === controller) active = null
  }
}
onMounted(refresh)
onBeforeUnmount(() => active?.abort())
</script>

<template>
  <AppLayout>
    <section v-if="auth.user?.administrator" class="ops-page">
      <RouterLink to="/me" class="prp-inline-link">返回我的</RouterLink>
      <header class="page-header">
        <div><p class="eyebrow">MATRIX PRP / OBSERVABILITY</p>
          <h1>统一监控与运维</h1>
          <p>查看基础可用性，进入独立监控平台。</p>
        </div>
      </header>
      <el-card shadow="never">
        <template #header><strong>服务可达性</strong></template>
        <p role="status">{{ state === 'reachable' ? '基础 API 可达' : state === 'checking' ? '检查中' : '状态未知' }}</p>
        <p v-if="checkedAt"><small>最后检查：{{ checkedAt }}</small></p>
        <p>此检查不代表数据库、业务功能或其他服务健康。</p>
        <el-button :loading="state === 'checking'" @click="refresh">刷新可达性</el-button>
      </el-card>
      <el-card shadow="never">
        <template #header><strong>Grafana 监控与告警</strong></template>
        <p>基础设施、应用指标、历史趋势和告警由独立监控平台负责。</p>
        <a v-if="grafanaUrl" :href="grafanaUrl" target="_blank" rel="noopener noreferrer"
          referrerpolicy="no-referrer" class="prp-inline-link">打开 Grafana（独立认证）</a>
        <p v-else role="status">监控入口未配置；运行状态未知。</p>
      </el-card>
      <el-card shadow="never">
        <template #header><strong>智能运维</strong></template>
        <p>只读指标分析使用独立授权的运维 MCP。远程执行使用独立执行专项，本页面不提供命令入口。</p>
        <p>真实连接及授权状态尚未由本页面验证。</p>
      </el-card>
    </section>
  </AppLayout>
</template>

<style scoped>
.ops-page { display: grid; gap: 16px; max-width: 880px; margin: 0 auto; }
.ops-page p { overflow-wrap: anywhere; }
.ops-page .prp-inline-link { width: fit-content; }
</style>
