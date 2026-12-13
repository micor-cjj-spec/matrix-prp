import assert from 'node:assert/strict'
import { readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { spawnSync } from 'node:child_process'
import test from 'node:test'

const workflow = readFileSync(new URL('./main-pr-source-gate.workflow.yml.example', import.meta.url), 'utf8')
const block = workflow.match(/^        run: \|\n((?:^(?: {10}[^\n]*|[ \t]*)\n)*)/m)
assert.ok(block, 'review template must contain one literal shell step')
assert.match(block[1], /^ {10}PY$/m, 'complete Python heredoc must be extracted')
const script = block[1].split('\n').map(line => line.startsWith('          ') ? line.slice(10) : line).join('\n')
const repo = 'micor-cjj-spec/matrix-prp'
const owner = { id: 1261866723, full_name: repo }
const example = () => ({
  action: 'opened', repository: { ...owner },
  pull_request: { base: { ref: 'main', repo: { ...owner } }, head: { ref: 'dev', repo: { ...owner } } }
})
function run(event, env = {}, raw = false) {
  const dir = mkdtempSync(join(tmpdir(), 'prp-source-gate-'))
  try {
    const file = join(dir, 'event.json')
    writeFileSync(file, raw ? event : JSON.stringify(event), { mode: 0o600 })
    return spawnSync('bash', ['-c', script], {
      env: { PATH: process.env.PATH ?? '/usr/bin:/bin', GITHUB_EVENT_NAME: 'pull_request_target',
        GITHUB_REPOSITORY: repo, GITHUB_REPOSITORY_ID: String(owner.id), GITHUB_EVENT_PATH: file, ...env },
      encoding: 'utf8', timeout: 10000
    })
  } finally { rmSync(dir, { recursive: true, force: true }) }
}
test('exact no-checkout trusted-base template remains inert and read-only', () => {
  assert.match(workflow, /pull_request_target:\s*\n\s*branches: \[main\]/)
  assert.match(workflow, /types: \[opened, reopened, synchronize, edited, ready_for_review\]/)
  assert.match(workflow, /permissions:\s*\n\s*contents: read/)
  assert.match(workflow, /name: main-pr-source-dev/)
  assert.doesNotMatch(workflow, /\n\s*uses:|\bsecrets\.|\bcontents: write|workflow_dispatch:|\n\s*push:|\n\s*pull_request:|\$\{\{/)
  assert.match(script, /python3 -I -/)
  assert.match(script, /set -euo pipefail/)
})
for (const action of ['opened','reopened','synchronize','edited','ready_for_review']) {
  test('accept exact source for ' + action, () => {
    const result = run({...example(), action})
    assert.equal(result.status, 0, result.stderr)
    assert.match(result.stdout, /^PASS main-pr-source-dev:/)
  })
}
const cases = [
  ['feature', e => { e.pull_request.head.ref = 'feature' }],
  ['case variant', e => { e.pull_request.head.ref = 'Dev' }],
  ['shell metacharacters', e => { e.pull_request.head.ref = 'dev; echo NEVER_EXECUTE' }],
  ['fork with same name', e => { e.pull_request.head.repo.id = 123 }],
  ['fork with same id', e => { e.pull_request.head.repo.full_name = 'fork/matrix-prp' }],
  ['wrong base id', e => { e.pull_request.base.repo.id = 123 }],
  ['wrong base name', e => { e.pull_request.base.repo.full_name = 'fork/matrix-prp' }],
  ['wrong outer id', e => { e.repository.id = 123 }],
  ['wrong outer name', e => { e.repository.full_name = 'fork/matrix-prp' }],
  ['other target', e => { e.pull_request.base.ref = 'release' }],
  ['deleted fork', e => { e.pull_request.head.repo = null }],
  ['missing head', e => { delete e.pull_request.head }],
  ['missing outer repo', e => { delete e.repository }],
  ['string id', e => { e.repository.id = String(owner.id) }],
  ['bool id', e => { e.repository.id = true }],
  ['zero id', e => { e.repository.id = 0 }],
  ['wrong action', e => { e.action = 'closed' }],
  ['malformed action', e => { e.action = [] }],
  ['PR body cannot authorize', e => { e.pull_request.head.ref = 'feature'; e.pull_request.body = 'dev -> main' }],
  ['null', () => null],
  ['array', () => []],
]
function denied(result) {
  assert.equal(result.status, 1, result.stderr)
  assert.match(result.stderr, /^FAIL main-pr-source-dev:/)
  assert.equal(result.stdout, '')
  assert.doesNotMatch(result.stderr, /NEVER_EXECUTE/)
}
for (const [name, mutate] of cases) test('deny ' + name, () => {
  const e = example()
  const replacement = mutate(e)
  denied(run(replacement === undefined ? e : replacement))
})
for (const [name, env] of [
  ['ordinary PR', {GITHUB_EVENT_NAME:'pull_request'}],
  ['push', {GITHUB_EVENT_NAME:'push'}],
  ['dispatch', {GITHUB_EVENT_NAME:'workflow_dispatch'}],
  ['missing repo', {GITHUB_REPOSITORY:''}],
  ['wrong repo id', {GITHUB_REPOSITORY_ID:'123'}],
  ['missing repo id', {GITHUB_REPOSITORY_ID:''}],
  ['missing event file', {GITHUB_EVENT_PATH:''}],
]) test('deny context ' + name, () => denied(run(example(), env)))
for (const [name, raw] of [
  ['invalid JSON', '{bad'],
  ['duplicate key', '{"action":"opened","action":"closed"}'],
  ['oversize', ' '.repeat(1024*1024+1)],
]) test('deny ' + name, () => denied(run(raw, {}, true)))
