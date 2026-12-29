// Only fetch this run's two staging health artifacts. No inputs from issues or PRs.
import { createHash, sign } from 'node:crypto';
import { writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const repo = 'micor-cjj-spec/matrix-prp';
const branch = 'uat/prp-staging-health';
const owner = 123868412;
const repoId = 1261866723;
const appId = 6448625;
const installId = 198961965;
const slug = 'prp-staging-audit-1261866723';
const review = '2ceebcc692d89fdeb7c3deaaa5affac0741b068e';
const roles = ['observe', 'review / compare', 'verify'];
const permissions = { actions: 'read', metadata: 'read' };

function check(ok, reason) {
  if (!ok) throw new Error(reason);
}

function readOnly(p) {
  return p.actions === 'read' && p.metadata === 'read' && Object.keys(p).length === 2;
}

export function checkIdentity(app, installation) {
  check(app.id === appId && app.owner.id === owner && app.slug === slug, 'wrong app');
  check(installation.id === installId && installation.app_id === appId &&
    installation.app_slug === slug && installation.account.id === owner &&
    installation.target_type === 'User' && installation.suspended_at === null &&
    installation.repository_selection === 'selected', 'wrong installation');
  for (const item of [app, installation]) {
    check(readOnly(item.permissions) && item.events.length === 0, 'unexpected permissions or events');
  }
}

export function checkRepo(list) {
  check(list.total_count === 1 && list.repositories.length === 1 &&
    list.repositories[0].id === repoId && list.repositories[0].full_name === repo, 'wrong repository scope');
}

export function checkRun(run, id, attempt, sha) {
  check(run.id === id && run.run_attempt === attempt && run.head_sha === sha &&
    run.workflow_id === 472480995 && run.path === '.github/workflows/prp-staging-health.yml' &&
    run.event === 'push' && run.head_branch === branch && run.status === 'in_progress' &&
    run.actor.id === owner && run.triggering_actor.id === owner &&
    run.repository.id === repoId && run.head_repository.id === repoId, 'wrong run');
  const refs = run.referenced_workflows;
  check(refs.length === 1 && refs[0].sha === review &&
    refs[0].path === repo + '/.github/workflows/prp-staging-health-review.yml@' + review, 'unexpected reviewer');
}

export function checkJobs(jobs, id, attempt, sha) {
  check(jobs.length === 4, 'wrong job count');
  const completed = roles.map(name => jobs.find(j => j.name === name));
  const current = jobs.find(j => j.name === 'app-audit');
  for (const j of [...completed, current]) {
    check(j && j.run_id === id && j.run_attempt === attempt && j.head_sha === sha &&
      j.runner_group_name === 'GitHub Actions' && j.runner_name.startsWith('GitHub Actions '), 'wrong runner');
  }
  check(current.status === 'in_progress' && new Set(jobs.map(j => j.runner_name)).size === 4, 'runner reused');
  return completed.map(j => {
    check(j.conclusion === 'success' && j.steps.length > 0 &&
      j.steps.every(s => s.conclusion === 'success'), 'incomplete upstream job');
    return { id: j.id, start: Date.parse(j.started_at), end: Date.parse(j.completed_at) };
  });
}

export function selectArtifact(items, name, id, sha) {
  const found = items.filter(a => a.name === name);
  check(found.length === 1, 'missing or duplicate artifact');
  const a = found[0];
  check(a.expired === false && a.workflow_run.id === id && a.workflow_run.head_sha === sha &&
    Number.isSafeInteger(a.id) && a.id > 0 && a.size_in_bytes > 0 && a.size_in_bytes <= 8192 &&
    /^sha256:[0-9a-f]{64}$/.test(a.digest), 'artifact metadata mismatch');
  return a;
}

export function storageUrl(location) {
  const u = new URL(location);
  check(u.protocol === 'https:' && !u.username && !u.password && !u.port &&
    (u.hostname.endsWith('.blob.core.windows.net') || u.hostname.endsWith('.githubusercontent.com')),
    'untrusted artifact origin');
  return u;
}

export function jwt(key) {
  const now = Math.floor(Date.now() / 1000);
  const encode = obj => Buffer.from(JSON.stringify(obj)).toString('base64url');
  const input = encode({alg:'RS256',typ:'JWT'}) + '.' + encode({iat:now-60, exp:now+240, iss:String(appId)});
  return input + '.' + sign('RSA-SHA256', Buffer.from(input), key).toString('base64url');
}

export async function api(path, token, method='GET', expected=200, body) {
  const res = await fetch('https://api.github.com' + path, {
    method, redirect:'manual', signal:AbortSignal.timeout(15000),
    headers: { Authorization:'Bearer ' + token, Accept:'application/vnd.github+json',
      'Content-Type':'application/json', 'User-Agent':'PRP-Staging-Health-Audit' },
    body: body && JSON.stringify(body)
  });
  check(res.status === expected, 'GitHub HTTP ' + res.status);
  if (expected === 302) return storageUrl(res.headers.get('location'));
  if (expected !== 204) return res.json();
}

export async function withAccess(auth, use, request=api) {
  const app = await request('/app',auth);
  const install = await request('/app/installations/' + installId,auth);
  checkIdentity(app, install);
  const access = await request('/app/installations/' + installId + '/access_tokens',auth,'POST',201,{permissions});
  try {
    check(readOnly(access.permissions), 'wrong token permissions');
    checkRepo(await request('/installation/repositories',access.token));
    return await use(access.token);
  } finally {
    await request('/installation/token',access.token,'DELETE',204);
  }
}

async function main() {
  const env = process.env;
  const id = Number(env.GITHUB_RUN_ID), attempt = Number(env.GITHUB_RUN_ATTEMPT), sha = env.GITHUB_SHA;
  check(env.GITHUB_REPOSITORY === repo && env.GITHUB_REF === 'refs/heads/' + branch &&
    env.GITHUB_EVENT_NAME === 'push' && env.GITHUB_JOB === 'app-audit' &&
    Number.isSafeInteger(id) && id > 0 && Number.isSafeInteger(attempt) && attempt > 0 &&
    /^[a-f0-9]{40}$/.test(sha), 'wrong execution context');
  const auth = jwt(env.STAGING_HEALTH_KEY);
  delete env.STAGING_HEALTH_KEY;
  const prefix = '/repos/' + repo + '/actions/runs/' + id;
  const report = await withAccess(auth, async token => {
    checkRun(await api(prefix,token),id,attempt,sha);
    const jobs = checkJobs((await api(prefix + '/attempts/' + attempt + '/jobs',token)).jobs,id,attempt,sha);
    const list = await api(prefix + '/artifacts?per_page=100',token);
    const artifacts = {};
    for (const [role, file] of [['read','first.json'],['health','health-receipt.json']]) {
      const item = selectArtifact(list.artifacts,'staging-' + role + '-' + id + '-' + attempt,id,sha);
      const url = await api('/repos/' + repo + '/actions/artifacts/' + item.id + '/zip',token,'GET',302);
      // Never forward the bearer token to object storage.
      const response = await fetch(url,{redirect:'error',signal:AbortSignal.timeout(15000)});
      check(response.status === 200,'artifact unavailable');
      const chunks = [];
      let n = 0;
      for await (const chunk of response.body) {
        n += chunk.length;
        check(n <= item.size_in_bytes,'oversized archive');
        chunks.push(chunk);
      }
      const raw = Buffer.concat(chunks);
      check(n === item.size_in_bytes && 'sha256:' + createHash('sha256').update(raw).digest('hex') === item.digest,
        'artifact digest mismatch');
      writeFileSync(file + '.zip',raw,{flag:'wx',mode:0o600});
      artifacts[file] = {id:item.id,digest:item.digest};
    }
    return {appId,installId,repo,id,attempt,sha,review,jobs,artifacts};
  });
  writeFileSync('audit-input.json', JSON.stringify({...report,tokenRevoked:true}),{flag:'wx',mode:0o600});
  console.log('PASS App identity, single repository, independent hosted jobs, ZIP digests and token revocation');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(e => {
    // Never log response bodies, redirect URLs, credentials or raw exceptions.
    const safe = /^(?:GitHub HTTP [0-9]{3}|wrong [a-z ]+|unexpected [a-z ]+|artifact [a-z ]+|runner reused|untrusted artifact origin|incomplete upstream job|missing or duplicate artifact)$/;
    console.error('Health audit refused', safe.test(e.message) ? e.message : 'authentication or transport failure');
    process.exitCode = 1;
  });
}
