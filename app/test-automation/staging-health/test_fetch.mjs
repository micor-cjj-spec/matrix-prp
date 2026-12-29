import {strict as assert} from 'node:assert';
import test from 'node:test';
import {checkIdentity, checkRepo, checkRun, checkJobs, selectArtifact, storageUrl, withAccess} from './fetch-audit.mjs';

const owner={id:123868412}, slug='prp-staging-audit-1261866723';
const permissions={actions:'read',metadata:'read'};
const app={id:6448625,owner,slug,permissions,events:[]};
const install={id:198961965,app_id:app.id,app_slug:slug,account:owner,target_type:'User',
  suspended_at:null,repository_selection:'selected',permissions,events:[]};
const repo={id:1261866723,full_name:'micor-cjj-spec/matrix-prp'};
const selected={total_count:1,repositories:[repo]};
const sha='a'.repeat(40);
const review='2ceebcc692d89fdeb7c3deaaa5affac0741b068e';
const run={id:4,run_attempt:2,head_sha:sha,workflow_id:472480995,path:'.github/workflows/prp-staging-health.yml',
  event:'push',head_branch:'uat/prp-staging-health',status:'in_progress',actor:owner,triggering_actor:owner,
  repository:repo,head_repository:repo,referenced_workflows:[{sha:review,
    path:repo.full_name+'/.github/workflows/prp-staging-health-review.yml@'+review}]};

test('only the private staging reader and one selected repository',()=>{
  checkIdentity(app,install);
  checkRepo(selected);
  for(const patch of [{permissions:{...permissions,issues:'read'}},{id:1},{events:['push']},
      {repository_selection:'all'},{suspended_at:'expired'}]){
    assert.throws(()=>checkIdentity(app,{...install,...patch}));
  }
  assert.throws(()=>checkRepo({...selected,total_count:2}));
});
test('run and fixed reviewer binding',()=>{
  checkRun(run,4,2,sha);
  for(const change of [{head_branch:'main'},{event:'pull_request'},{run_attempt:1},
    {head_repository:{id:1}},{triggering_actor:{id:1}},{referenced_workflows:[]}]){
    assert.throws(()=>checkRun({...run,...change},4,2,sha));
  }
});
test('requires four isolated jobs and successful upstream steps',()=>{
  const jobs=['observe','review / compare','verify','app-audit'].map((name,i)=>({
    name,id:i+1,runner_name:'GitHub Actions '+i,runner_group_name:'GitHub Actions',head_sha:sha,
    run_attempt:2,run_id:4,steps:[{conclusion:'success'}],conclusion:'success',status:i===3?'in_progress':'completed'}));
  assert.equal(checkJobs(jobs,4,2,sha).length,3);
  jobs[0].steps[0].conclusion='skipped';
  assert.throws(()=>checkJobs(jobs,4,2,sha));
  jobs[0].steps[0].conclusion='success';
  jobs[1].runner_name=jobs[0].runner_name;
  assert.throws(()=>checkJobs(jobs,4,2,sha));
});
test('reject duplicates, stale evidence and untrusted redirect origins',()=>{
  const a={id:10,expired:false,name:'read',workflow_run:{id:4,head_sha:sha},size_in_bytes:400,digest:'sha256:'+sha+'a'.repeat(24)};
  assert.equal(selectArtifact([a],'read',4,sha),a);
  for(const list of [[a,a],[{...a,expired:true}],[{...a,size_in_bytes:9000}]]){
    assert.throws(()=>selectArtifact(list,'read',4,sha));
  }
  for(const url of ['http://a.blob.core.windows.net/','https://a.blob.core.windows.net.invalid/',
    'https://u@a.blob.core.windows.net/','https://localhost/']) assert.throws(()=>storageUrl(url));
});
test('revoke on success, evidence rejection and unexpected scope',async()=>{
  for(const outcome of ['ok','throw','extra']){
    const calls=[];
    async function mock(path,token,method){
      calls.push([path,method]);
      return [app,install,{token:'fixture',permissions},outcome==='extra'?{}:selected][calls.length-1];
    }
    const task=withAccess('test',async()=>{if(outcome==='throw') throw Error('fixture');return 1;},mock);
    if(outcome==='ok') assert.equal(await task,1);
    else await assert.rejects(task);
    assert.deepEqual(calls.at(-1),['/installation/token','DELETE']);
  }
});
