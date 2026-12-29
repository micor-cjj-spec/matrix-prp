// Validate the two upstream artifacts using the existing read-only App.
// This step receives metadata only. The artifact files are downloaded afterwards.
import { writeFileSync } from 'node:fs';
import { jwt, withAccess, api } from '../fetch-audit.mjs';
import { context } from './receipt.mjs';

const check = ok => { if (!ok) throw new Error('provenance rejected'); };

async function main() {
  const e=process.env;
  const {run,attempt,sha}=context(e);
  check(e.GITHUB_JOB==='review');
  const prefix='/repos/micor-cjj-spec/matrix-prp/actions/runs/'+run;
  const auth=jwt(e.STAGING_HEALTH_KEY);
  delete e.STAGING_HEALTH_KEY;
  const report=await withAccess(auth, async token=>{
    const r=await api(prefix,token);
    check(r.path==='.github/workflows/prp-native-self-check.yml' && r.head_sha===sha &&
      r.head_branch==='uat/prp-staging-health' && r.event==='push' && r.head_repository.id===1261866723 &&
      r.repository.id===1261866723 && r.actor.id===123868412 && r.triggering_actor.id===123868412 &&
      String(r.id)===run && String(r.run_attempt)===attempt && r.status==='in_progress');
    const {jobs}=await api(prefix+'/attempts/'+attempt+'/jobs',token);
    check(jobs.length===3 && new Set(jobs.map(j=>j.runner_name)).size===3);
    const ids={};
    for (const name of ['submit','execute','review']) {
      const j=jobs.find(item=>item.name===name);
      check(j && j.head_sha===sha && String(j.run_attempt)===attempt && String(j.run_id)===run &&
        j.runner_group_name==='GitHub Actions' && j.runner_name.startsWith('GitHub Actions '));
      if(name==='review') check(j.status==='in_progress');
      else check(j.conclusion==='success' && j.steps.length && j.steps.every(s=>s.conclusion==='success'));
      ids[name]=j.id;
    }
    const {artifacts}=await api(prefix+'/artifacts?per_page=100',token);
    const archives={};
    for (const [role,id,digest] of [['request',e.REQUEST_ID,e.REQUEST_DIGEST],['receipt',e.RESULT_ID,e.RESULT_DIGEST]]) {
      const matches=artifacts.filter(a=>a.name==='self-'+role+'-'+run+'-'+attempt);
      const a=matches[0];
      check(matches.length===1 && String(a.id)===id && !a.expired && a.size_in_bytes>0 && a.size_in_bytes<8192 &&
        a.workflow_run.head_sha===sha && String(a.workflow_run.id)===run &&
        /^[a-f0-9]{64}$/.test(digest) && a.digest==='sha256:'+digest);
      archives[role]={id:a.id,digest:a.digest};
    }
    return {app:6448625,installation:198961965,run,attempt,sha,ids,archives};
  });
  writeFileSync('provenance.json',JSON.stringify({...report,tokenRevoked:true})+'\n',{flag:'wx'});
  console.log('PASS App identity, isolated jobs, artifact IDs and digests, access revoked');
}
main().catch(()=>{console.error('Native audit refused provenance');process.exitCode=1;});
