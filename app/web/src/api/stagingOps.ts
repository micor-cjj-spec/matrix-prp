import { apiClient, type ApiResponse } from './client'

export const types = { ALL: '综合巡检', RESOURCES: '服务器资源', CONTAINERS: 'Docker 容器', HEALTH: '服务健康', LOGS: '日志摘要' } as const
export const states = { QUEUED: '已下发', RUNNING: '采集中', SUCCEEDED: '采集完成', PARTIAL: '部分可用', FAILED: '采集失败', INVALID: '结果未通过校验', TIMEOUT: '等待超时' } as const
export interface Task {
  id: string
  kind: keyof typeof types
  minutes: number
  status: keyof typeof states
  created: number
  changed: number
  metrics: Record<string, number>
}
const path = '/admin/staging-ops'
export async function listOps() {
  return (await apiClient.get<ApiResponse<Task[]>>(path)).data.data
}
export async function startOps(kind: Task['kind'], minutes: number) {
  return (await apiClient.post<ApiResponse<Task>>(path, { kind, minutes })).data.data
}
