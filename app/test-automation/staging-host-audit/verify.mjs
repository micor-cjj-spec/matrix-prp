// Verify an operator observation, not a request to run code on a server.
import {createHash, createPublicKey, verify} from 'node:crypto';
import {writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {api, jwt, withAccess} from '../staging-health/fetch-audit.mjs';

const repo='micor-cjj-spec/matrix-prp';
const branch='refs/heads/uat/prp-staging-health';
const verifier='ba54cc5ad0484bef2e1a59241682df8af82fab4c09622ba918c9bd976fe3cc1e';
const mainSha='41917030a10a0606c6c063979510dc3723b09e98';
const hash=b=>createHash('sha256').update(b).digest('hex');
const check=v=>{ if(!v) throw new Error('staging evidence rejected'); };

export function verifyObservation(bundle, expected, now) {
  const {key,data,signature}=bundle;
  const spki=Buffer.from(key,'base64'), raw=Buffer.from(data,'base64');
  check(hash(spki)===verifier && raw.length<=1024 && hash(raw)===expected);
  const publicKey=createPublicKey({key:spki,type:'spki',format:'der'});
  check(verify('sha256',raw,publicKey,Buffer.from(signature,'base64')));
  const m=JSON.parse(raw);
  const {started,observed,finished,task,probeRun,probeJob}=m;
  check([started,observed,finished,probeRun,probeJob].every(v=>Number.isSafeInteger(v)&&v>0));
  check(started<=observed && observed<=finished && finished-started<=30 &&
    finished<=now+5 && now-started<=1800);
  check(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(task));
  const exact={exitCode:0,finished,kernelFieldsVerified:true,main:mainSha,nonRoot:true,observed,
    operation:'host.info',pinnedHostMatched:true,probeAttempt:1,probeJob,probeRun,
    productionActiveSinceStable:true,resource:'self',scope:'existing-staging-backend',
    source:'operator-observed',stagingHealthyBeforeAndAfter:true,stagingIdentityAndStartStable:true,
    started,status:'SUCCEEDED',task,version:1};
  check(raw.equals(Buffer.from(JSON.stringify(exact)+'\n')));
  return m;
}

export function verifyProbe(m,r,jobs) {
  check(r.id===m.probeRun && r.workflow_id===432416254 && r.run_attempt===1 &&
    r.path==='.github/workflows/remote-executor-v11.yml' && r.event==='workflow_dispatch' &&
    r.status==='completed' && r.conclusion==='success' && r.head_sha===m.main && r.head_branch==='main' &&
    r.actor.id===123868412 && r.triggering_actor.id===123868412 &&
    r.repository.id===1261866723 && r.head_repository.id===1261866723);
  const probe=jobs.find(j=>j.name==='connectivity-only');
  check(jobs.length===2 && jobs.some(j=>j.name==='relay' && j.conclusion==='skipped'));
  check(probe.id===m.probeJob && probe.conclusion==='success' && probe.runner_group_name==='GitHub Actions' &&
    probe.run_id===m.probeRun && probe.run_attempt===1 && probe.head_sha===m.main &&
    probe.steps.some(s=>s.name==='Check pinned SSH authentication and closed receiver') &&
    probe.steps.every(s=>s.conclusion==='success'));
  const age=m.started-Date.parse(probe.completed_at)/1000;
  check(age>=0 && age<=900);
}

async function main(){
  const e=process.env;
  check(e.GITHUB_REPOSITORY===repo && e.GITHUB_REF===branch && e.GITHUB_ACTIONS==='true' &&
    e.GITHUB_ACTOR_ID==='123868412' && e.GITHUB_EVENT_NAME==='push' && e.GITHUB_RUN_ATTEMPT==='1');
  const now=Math.floor(Date.now()/1000);
  const m=verifyObservation(JSON.parse(e.SIGNED_OBSERVATION), e.EXPECTED_SHA256, now);
  delete e.SIGNED_OBSERVATION;
  const auth=jwt(e.STAGING_HEALTH_KEY);
  delete e.STAGING_HEALTH_KEY;
  const path='/repos/'+repo+'/actions/runs/'+m.probeRun;
  await withAccess(auth,async token=>{
    const r=await api(path,token);
    const j=await api(path+'/attempts/1/jobs',token);
    verifyProbe(m,r,j.jobs);
  });
  const report={scope:m.scope,operation:'host.info/self',execution:'operator-observed',
    signer:'local-review-v1',measurementSha256:e.EXPECTED_SHA256,probeRun:m.probeRun,
    relay:'skipped',app:6448625,tokenRevoked:true,run:e.GITHUB_RUN_ID,commit:e.GITHUB_SHA,
    verifiedAt:now,decision:'verified'};
  writeFileSync('staging-attestation.json',JSON.stringify(report)+'\n',{flag:'wx'});
  console.log('PASS signed operator observation, pinned staging connectivity evidence, relay skipped and App access revoked');
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  main().catch(()=>{console.error('Staging receipt not verified');process.exitCode=1;});
}
