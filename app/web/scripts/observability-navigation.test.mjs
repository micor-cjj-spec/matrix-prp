import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { basicHealthReachable, grafanaLandingUrl } from '../src/utils/observabilityNavigation.ts'

test('Grafana is opt-in and only accepts an uncredentialed HTTPS navigation URL', () => {
  assert.equal(grafanaLandingUrl('https://grafana.example.test/monitor/'), 'https://grafana.example.test/monitor/')
  for (const value of [undefined, '', 'http://grafana.example.test', '//grafana.example.test',
    'javascript:alert(1)', 'https://user:secret@grafana.example.test/', 'https://grafana.example.test/?token=x',
    'https://grafana.example.test/#fragment', ' https://grafana.example.test',
    'https://grafana.example.test\\@other.example.test', 'https://', 123]) {
    assert.equal(grafanaLandingUrl(value), null)
  }
})
test('API reachability requires the exact basic-health envelope, never a runtime claim', () => {
  assert.equal(basicHealthReachable({ code: 'SUCCESS', data: { status: 'UP', service: 'matrix-prp-backend' } }), true)
  for (const value of [null, {}, { code: 'ERROR', data: { status: 'UP', service: 'matrix-prp-backend' } },
    { code: 'SUCCESS', data: { status: 'DEGRADED', service: 'matrix-prp-backend' } },
    { code: 'SUCCESS', data: { status: 'UP', service: 'other' } }]) assert.equal(basicHealthReachable(value), false)
})
test('entry reuses existing admin guard and never forwards credentials or calls runtime diagnostics', () => {
  const read = path => readFileSync(new URL(path, import.meta.url), 'utf8')
  const router = read('../src/router/index.ts')
  const me = read('../src/views/MeView.vue')
  const view = read('../src/views/ObservabilityView.vue')
  assert.match(router, /path: '\/me\/observability'[\s\S]{0,230}adminOnly: true/)
  assert.match(me, /v-if="auth.user\?\.administrator"[\s\S]{0,400}to="\/me\/observability"/)
  assert.match(view, /v-if="auth.user\?\.administrator"/)
  assert.match(view, /apiClient\.get<unknown>\('\/health'/)
  assert.match(view, /rel="noopener noreferrer"/)
  assert.match(view, /referrerpolicy="no-referrer"/)
  assert.doesNotMatch(view, /\/health\/runtime|\/actuator|fetch\(|<iframe|apiClient\.(post|put|patch|delete)\(/)
})
