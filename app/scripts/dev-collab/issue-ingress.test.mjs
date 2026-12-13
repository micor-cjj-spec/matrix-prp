import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {validateTaskScopeList} from './task-scope-policy.mjs'
import {validateIssueEvent} from './issue-ingress.mjs'
import {OWNER_RULESET_DIGEST,OWNER_RULESET_REVISION,historicalNote} from './ruleset-415-attestation.mjs'
const owner='micor-cjj-spec',repo=owner+'/matrix-prp',sha='a'.repeat(40)
const env=()=>({GITHUB_ACTIONS:'true',GITHUB_EVENT_NAME:'issues',
 GITHUB_EVENT_ACTION:'opened',GITHUB_REF:'refs/heads/main',GITHUB_REPOSITORY:repo,
 GITHUB_REPOSITORY_OWNER:owner,GITHUB_ACTOR:owner,GITHUB_SHA:sha,
 GITHUB_WORKFLOW_REF:repo+'/.github/workflows/prp-collab-issue-ingress.yml@refs/heads/main'})
const request=()=>({schema_version:1,action:'claim',
 request_id:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
 requirement_id:'REQ-20261031-001',task_id:'T-001',
 worker_id:'chat-123',expected_version:1})
const event=()=>({action:'opened',sender:{login:owner,id:123868412,type:'User'},
 repository:{full_name:repo,default_branch:'main',owner:{login:owner,id:123868412}},
 issue:{number:149,title:'[PRP-COLLAB-REQUEST]',state:'open',
  user:{login:owner,id:123868412},author_association:'OWNER',body:JSON.stringify(request())}})
const reject=(e,code,environment=env(),current=null)=>
 assert.throws(()=>validateIssueEvent(environment,e,current),x=>x.code===code)
test('authenticated owner-authored issue opens a strict task claim without workflow clicking',()=>{
 const e=event(),x=validateIssueEvent(env(),e,e.issue)
 assert.equal(x.command.type,'claim')
 assert.equal(x.expected_version,1)
 assert.equal(x.actor,owner)
 assert.equal(x.source_issue,149)
 assert.equal(x.recoveryAuthorized,false)
})
test('unauthorized trigger, issue author, PR, wrong workflow and edited issue fail closed',()=>{
 const e=event()
 reject(e,'INGRESS_UNTRUSTED_RUN',{...env(),GITHUB_ACTOR:'attacker'})
 reject(e,'INGRESS_UNTRUSTED_RUN',{...env(),GITHUB_REF:'refs/heads/evil'})
 reject(e,'INGRESS_UNTRUSTED_RUN',{...env(),GITHUB_EVENT_NAME:'issue_comment'})
 reject(e,'INGRESS_UNTRUSTED_RUN',{...env(),GITHUB_WORKFLOW_REF:'evil'})
 reject({...e,sender:{login:'attacker',id:202,type:'User'}},'INGRESS_UNTRUSTED_ISSUE')
 reject({...e,repository:{...e.repository,owner:{login:owner,id:202}}},'INGRESS_UNTRUSTED_ISSUE')
 reject({...e,repository:{...e.repository,owner:{login:owner,id:202}},sender:{...e.sender,id:202},issue:{...e.issue,user:{login:owner,id:202}}},'INGRESS_UNTRUSTED_ISSUE')
 reject({...e,issue:{...e.issue,user:{login:owner,id:202}}},'INGRESS_UNTRUSTED_ISSUE')
 reject({...e,issue:{...e.issue,pull_request:{url:'forged'}}},'INGRESS_UNTRUSTED_ISSUE')
 reject(e,'INGRESS_ISSUE_MODIFIED',env(),{...e.issue,body:'{"edited":true}'})
 reject(e,'INGRESS_ISSUE_MODIFIED',env(),{...e.issue,state:'closed'})
 reject(e,'INGRESS_ISSUE_MODIFIED',env(),{...e.issue,author_association:'COLLABORATOR'})
})
test('arbitrary JSON fields, code shell or excessive payload are rejected',()=>{
 const e=event()
 e.issue.body=JSON.stringify({...request(),admin_bypass:true})
 reject(e,'INGRESS_BODY_FIELDS')
 e.issue.body='{"bad":"json",}'
 reject(e,'INGRESS_BODY_NOT_JSON')
 e.issue.body='x'.repeat(5000)
 reject(e,'INGRESS_BODY_SIZE')
 e.issue.body=JSON.stringify({...request(),action:'migrate'})
 reject(e,'INGRESS_REQUIRED')
 e.issue.body=JSON.stringify({...request(),worker_id:'foo; echo pwned'})
 reject(e,'INGRESS_REQUIRED')
 e.issue.body=JSON.stringify({...request(),claim_id:'a'.repeat(36)})
 reject(e,'INGRESS_ACTION_FIELDS')
})
test('takeover requires exact old claim, old Git SHA, explicit reason and stays owner-gated',()=>{
 const e=event();const p={...request(),action:'takeover',worker_id:'chat-old',
 new_worker_id:'chat-new',expected_claim_id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
 expected_head_sha:sha,note:'Original chat became unusable'}
 e.issue.body=JSON.stringify(p)
 const out=validateIssueEvent(env(),e,e.issue)
 assert.equal(out.recoveryAuthorized,true)
 assert.equal(out.command.claim_id,p.expected_claim_id)
 assert.equal(out.command.expected_claim_id,p.expected_claim_id)
 assert.equal(out.command.expected_version,p.expected_version)
 e.issue.body=JSON.stringify({...p,new_worker_id:'chat-old'})
 reject(e,'INGRESS_RECOVERY_FIELDS')
 e.issue.body=JSON.stringify({...p,note:''})
 reject(e,'INGRESS_NOTE')
})
test('progress and checkpoint require existing claim and clean checkpoint schema',()=>{
 const e=event(),p={...request(),action:'progress',note:'Reviewed files'}
 e.issue.body=JSON.stringify(p)
 reject(e,'INGRESS_CLAIM_REQUIRED')
 const cp={summary:'Committed feature code',next_step:'Run the unit tests',
 branch:'feat/task-001',head_sha:sha}
 e.issue.body=JSON.stringify({...request(),action:'checkpoint',
 claim_id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',checkpoint:cp})
 assert.equal(validateIssueEvent(env(),e).command.checkpoint.head_sha,sha)
 e.issue.body=JSON.stringify({...request(),action:'checkpoint',
 claim_id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
 checkpoint:{...cp,origin:'owner_verified_git'}})
 reject(e,'INGRESS_CHECKPOINT_FIELDS')
})

test('one-click-free V0 to V1 request is owner-authenticated and pinned to exact commits',()=>{
 const e=event()
 const raw={schema_version:1,action:'migrate_v1',
  request_id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
  requirement_id:'REQ-20261031-001',
  expected_state_sha:'062036f7021e215ffbfdcbf5689d207a0549b68b',
  expected_proposal_sha:'bf80d5c384d5f687cb980b6e04127fc42167d7a8'}
 e.issue.body=JSON.stringify(raw)
 const out=validateIssueEvent(env(),e,e.issue)
 assert.equal(out.oneShotMigration,true)
 assert.equal(out.command.type,'migrate_v1')
 assert.equal(out.command.expected_proposal_sha,raw.expected_proposal_sha)
 const variants=[
  {...raw,expected_proposal_sha:'f'.repeat(40)},
  {...raw,expected_state_sha:'e'.repeat(40)},
  {...raw,task_id:'T-001'},
  {...raw,worker_id:'chat-A'},
  {...raw,action:'migrate_v2'}
 ]
 for(const data of variants){
  e.issue.body=JSON.stringify(data)
  assert.throws(()=>validateIssueEvent(env(),e),x=>
   ['INGRESS_UNAPPROVED_MIGRATION','INGRESS_REQUIRED'].includes(x.code))
 }
})

test('per-action field allowlist prevents smuggling unrelated or migration parameters',()=>{
 const e=event()
 const cases=[
  {...request(),head_sha:sha},
  {...request(),new_worker_id:'chat-next'},
  {...request(),expected_proposal_sha:sha},
  {...request(),action:'start',claim_id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',checkpoint:{}},
  {...request(),action:'progress',claim_id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',note:'Reviewed code',expected_head_sha:sha}
 ]
 for(const data of cases){
  e.issue.body=JSON.stringify(data)
  reject(e,'INGRESS_ACTION_FIELDS')
 }
 const takeover={...request(),action:'takeover',worker_id:'chat-old',
   new_worker_id:'chat-new',expected_version:12,expected_head_sha:sha,
   note:'Recover task from broken old session',
   expected_claim_id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
   claim_id:'cccccccc-cccc-4ccc-8ccc-cccccccccccc'}
 e.issue.body=JSON.stringify(takeover)
 reject(e,'INGRESS_TAKEOVER_EXPECTED_CLAIM')
})

test('owner Issue can request registration of a separately authored task Issue',()=>{
 const e=event()
 const data={schema_version:1,action:'register_task',
  request_id:'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
  requirement_id:'REQ-20261031-001',task_id:'T-010',worker_id:'chat-new',
  expected_version:9,issue_number:151,title:'Add dashboard filtering',
  depends_on:['T-009'],allowed_paths:['app/web/src/','app/backend/src/main/java/']}
 e.issue.body=JSON.stringify(data)
 const out=validateIssueEvent(env(),e,e.issue)
 assert.equal(out.command.type,'register_task')
 assert.equal(out.command.issue_number,151)
 assert.deepEqual(out.command.depends_on,['T-009'])
 assert.deepEqual(out.command.allowed_paths,data.allowed_paths)
 assert.equal(out.actorId,123868412)
 assert.equal(out.expected_version,9)
})
test('task registration rejects reserved scopes, malformed dependencies and hidden credentials',()=>{
 const e=event()
 const base={schema_version:1,action:'register_task',
  request_id:'dddddddd-dddd-4ddd-8ddd-dddddddddddd',
  requirement_id:'REQ-20261031-001',task_id:'T-010',worker_id:'chat-new',
  expected_version:9,issue_number:151,title:'Add dashboard filtering',
  depends_on:[],allowed_paths:['app/web/src/']}
 for(const data of [
  {...base,allowed_paths:['.github/workflows/']},
  {...base,allowed_paths:['app/scripts/dev-collab/']},
  {...base,allowed_paths:['app/docs/']},
  {...base,depends_on:['T-XYZ']},
  {...base,depends_on:['T-001','T-001']},
  {...base,claim_id:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'},
  {...base,allowed_paths:['app/web/src/','app/web/src/views/']}
 ]){
  e.issue.body=JSON.stringify(data)
  reject(e,data.claim_id?'INGRESS_ACTION_FIELDS':
    (data.depends_on.some(x=>!/^T-[0-9]{3}$/.test(x))||
     new Set(data.depends_on).size!==data.depends_on.length
      ?'INGRESS_TASK_DEPENDENCIES':'INGRESS_TASK_SCOPE'))
 }
})

test('Issue ingress workflow filters request Issues and mints least-privilege App token only after validation',()=>{
 const workflow=readFileSync(new URL('../../../.github/workflows/prp-collab-issue-ingress.yml',import.meta.url),'utf8')
 assert.match(workflow,/issues:\s*\n\s+types:\s*\[opened\]/)
 assert.match(workflow,/github\.event\.issue\.title == '\[PRP-COLLAB-REQUEST\]'/)
 assert.match(workflow,/github\.event\.repository\.owner\.id == 123868412/)
 assert.match(workflow,/github\.event\.sender\.id == 123868412/)
 assert.match(workflow,/github\.event\.issue\.author_association == 'OWNER'/)
 assert.match(workflow,/github\.event\.issue\.pull_request == null/)
 assert.match(workflow,/environment: prp-collab-automation/)
 assert.match(workflow,/repositories: matrix-prp/)
 assert.ok(workflow.includes('permission-contents: ${{ steps.validate.outputs.app_contents_permission }}'))
 assert.ok(workflow.includes('oneShotProbe===true?"read":"write"'))
 assert.match(workflow,/queue: max/)
 assert.doesNotMatch(workflow,/workflow_dispatch:|pull_request_target:|actions:\s*write/)
 const validation=workflow.indexOf('Validate original GitHub event against current Issue')
 const token=workflow.indexOf('Mint repository-scoped App token after event validation')
 const transaction=workflow.indexOf('Execute one strict Git CAS transaction')
 assert.ok(validation>=0&&token>validation&&transaction>token)
})

test('owner Issue read-only probe accepts only an exact four-field payload',()=>{
 const e=event()
 const request={schema_version:1,action:'probe',
   request_id:'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
   requirement_id:'REQ-20261031-001'}
 e.issue.body=JSON.stringify(request)
 const parsed=validateIssueEvent(env(),e,e.issue)
 assert.equal(parsed.oneShotProbe,true)
 assert.equal(parsed.command.type,'probe')
 assert.equal(parsed.recoveryAuthorized,false)
 assert.equal(parsed.source_issue,149)
 for(const payload of [
   {...request,task_id:'T-001'},
   {...request,expected_version:0},
   {...request,claim_id:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'},
   {...request,requirement_id:'REQ-20261031-002'},
   {...request,request_id:'not-a-uuid'}
 ]){
   e.issue.body=JSON.stringify(payload)
   reject(e,'INGRESS_UNAPPROVED_PROBE')
 }
})

test('registered task scopes reject nested Git metadata and governance roots',()=>{
 assert.equal(validateTaskScopeList(['app/web/src/']),true)
 assert.equal(validateTaskScopeList(['app/web/src/.git/config']),false)
 assert.equal(validateTaskScopeList(['app/web/src/.GIT/config']),false)
 assert.equal(validateTaskScopeList(['.github/workflows/']),false)
 assert.equal(validateTaskScopeList(['app/docs/dev-collab/']),false)
})

test('privileged and collaboration external Actions are pinned by full commit SHA',()=>{
 const paths=[
  '.github/workflows/feature-impact.yml',
  '.github/workflows/prp-collab-coordinator.yml',
  '.github/workflows/prp-collab-issue-ingress.yml',
  '.github/workflows/prp-collab-migration.yml',
  '.github/workflows/prp-dev-collab-contract.yml'
 ]
 for(const path of paths){
  const workflow=readFileSync(new URL('../../../'+path,import.meta.url),'utf8')
  const matches=[...workflow.matchAll(/^\s*(?:-\s*)?uses:\s*([^@\s]+)@([^\s]+)/gm)]
  assert.ok(matches.length>0,`${path} has no external actions to verify`)
  for(const match of matches){
   assert.match(match[2],/^[a-f0-9]{40}$/,`${path} contains an unpinned action: ${match[0]}`)
  }
 }
})

test('owner Issue accept carries exact PR/SHA and claim identity but never client review flags',()=>{
 const e=event()
 const p={schema_version:1,action:'accept',
  request_id:'baaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  requirement_id:'REQ-20261031-001',task_id:'T-001',
  worker_id:'chat-123',expected_version:10,
  claim_id:'11111111-1111-4111-8111-111111111111',
  pr_number:511,head_sha:'b'.repeat(40)}
 e.issue.body=JSON.stringify(p)
 const out=validateIssueEvent(env(),e,e.issue)
 assert.equal(out.command.type,'accept')
 assert.equal(out.command.claim_id,p.claim_id)
 assert.equal(out.command.pr_number,p.pr_number)
 assert.equal(out.command.head_sha,p.head_sha)
 assert.equal(out.expected_version,10)
 assert.equal(out.actor,owner)
 assert.equal(out.recoveryAuthorized,false)
 for(const changed of [
  {...p,claim_id:undefined},
  {...p,pr_number:undefined},
  {...p,head_sha:undefined},
  {...p,head_sha:'not-a-sha'},
  {...p,verifiedReviewContext:{ciVerified:true}},
  {...p,reviewerAuthorized:true},
  {...p,allow_merge:true},
  {...p,action:'close'}
 ]){
  e.issue.body=JSON.stringify(changed)
  assert.throws(()=>validateIssueEvent(env(),e,e.issue))
 }
})

test('historical owner action binds fresh attestation to original owner Issue and cannot forge flags',()=>{
 const e=event(),now=Date.parse('2026-11-25T07:40:20Z'),p={schema_version:1,action:'accept_historical_415',request_id:'baaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',requirement_id:'REQ-20261031-001',task_id:'T-001',worker_id:'chat_t001_delivery_20261125',expected_version:16,claim_id:'11111111-1111-4111-8111-111111111111',pr_number:415,head_sha:'ba05b6ebe5e435d7cd474bade5accb6fc0c71b65',expected_state_sha:'8ce0676fa6c193520264fd5ddc3ed528ecc352e5'}
 p.policy_attestation={schema_version:1,request_id:p.request_id,snapshot_sha256:OWNER_RULESET_DIGEST,rule_updated_at:OWNER_RULESET_REVISION,observed_at:'2026-11-25T07:40:00Z',expected_main_sha:sha,merge_sha:'5a30345529a1d07819069822a1b90e07b5376fcc'}
 e.issue.created_at='2026-11-25T07:40:20Z';e.issue.body=JSON.stringify(p)
 const v=validateIssueEvent(env(),e,e.issue,now)
 assert.equal(v.historical415,true);assert.equal(v.command.type,'accept');assert.equal(v.command.note,historicalNote(p.policy_attestation));assert.equal(v.expectedStateSha,p.expected_state_sha)
 assert.throws(()=>validateIssueEvent(env(),e,null,now))
 assert.throws(()=>validateIssueEvent(env(),e,{...e.issue,created_at:'2026-11-25T07:40:21Z'},now))
 assert.throws(()=>validateIssueEvent(env(),e,e.issue,now+600001))
 for(const bad of [{...p,expected_version:12},{...p,pr_number:416},{...p,task_id:'T-002'},{...p,expected_state_sha:'invalid-state-sha'},{...p,reviewerAuthorized:true},{...p,policy_attestation:undefined},{...p,policy_attestation:{...p.policy_attestation,request_id:'wrong'}},{...p,action:'accept',expected_state_sha:undefined,policy_attestation:undefined,note:historicalNote(p.policy_attestation)}]){
 e.issue.body=JSON.stringify(bad);assert.throws(()=>validateIssueEvent(env(),e,e.issue,now))
 }
})

test('ordinary accept transports owner note only in an authenticated original Issue with exact state SHA',()=>{
 const e=event(),stateSha='c'.repeat(40),note='PRP_RULESET_ATTESTATION_V1:'+JSON.stringify({expected_state_sha:stateSha})
 const p={...request(),action:'accept',claim_id:'11111111-1111-4111-8111-111111111111',
  pr_number:511,head_sha:'b'.repeat(40),expected_state_sha:stateSha,policy_attestation:note}
 e.issue.created_at='2026-11-25T07:40:20Z';e.issue.body=JSON.stringify(p)
 const validated=validateIssueEvent(env(),e,e.issue)
 assert.equal(validated.ownerPolicy,true);assert.equal(validated.command.note,note)
 assert.equal(validated.expectedStateSha,stateSha);assert.equal(validated.issueCreatedAt,e.issue.created_at)
 assert.equal(validated.historical415,undefined)
 assert.throws(()=>validateIssueEvent(env(),e),x=>x.code==='INGRESS_OWNER_POLICY_ISSUE_TIME')
 assert.throws(()=>validateIssueEvent(env(),e,{...e.issue,created_at:'2026-11-25T07:40:21Z'}),x=>x.code==='INGRESS_OWNER_POLICY_ISSUE_TIME')
 for(const bad of [{...p,expected_state_sha:undefined},{...p,policy_attestation:undefined},
  {...p,expected_state_sha:'d'.repeat(40)},{...p,policy_attestation:{}},{...p,policy_attestation:'PRP_RULESET_ATTESTATION_V1:not-json'},
  {...p,reviewerAuthorized:true},{...p,action:'start'}]){
  e.issue.body=JSON.stringify(bad);assert.throws(()=>validateIssueEvent(env(),e,e.issue))
 }
})

test('historical 446 requires explicit pinned owner Issue and distinct command fingerprint note',()=>{
 const e=event(),stateSha='c'.repeat(40),note='PRP_RULESET_ATTESTATION_V1:'+JSON.stringify({expected_state_sha:stateSha})
 const p={...request(),action:'accept_historical_446',task_id:'T-007',worker_id:'chat_t007_security_20261125',expected_version:20,claim_id:'11111111-1111-4111-8111-111111111111',pr_number:446,head_sha:'216b280386120f932eee28f22448d41bcaf82dec',expected_state_sha:stateSha,policy_attestation:note}
 e.issue.created_at='2026-11-26T03:00:00Z';e.issue.body=JSON.stringify(p)
 const out=validateIssueEvent(env(),e,e.issue)
 assert.equal(out.historical446,true);assert.equal(out.ownerPolicy,true);assert.equal(out.command.note,'PRP_HISTORICAL_446_V1:'+note)
 for(const bad of [{...p,task_id:'T-001'},{...p,pr_number:415},{...p,head_sha:sha},{...p,expected_version:19},{...p,policy_attestation:undefined},{...p,reviewerAuthorized:true}]){
   e.issue.body=JSON.stringify(bad);assert.throws(()=>validateIssueEvent(env(),e,e.issue))
 }
 e.issue.body=JSON.stringify({...p,action:'accept'})
 const ordinary=validateIssueEvent(env(),e,e.issue);assert.equal(ordinary.historical446,undefined);assert.equal(ordinary.command.note,note)
})

test('receipt actions require explicit owner Issue, exact state and no caller evidence',()=>{
 const e=event(),stateSha='c'.repeat(40),note='PRP_RULESET_ATTESTATION_V1:'+JSON.stringify({expected_state_sha:stateSha})
 const p={...request(),claim_id:'11111111-1111-4111-8111-111111111111',pr_number:461,head_sha:sha,expected_state_sha:stateSha,policy_attestation:note}
 e.issue.created_at='2026-11-26T06:00:00Z'
 for(const action of ['capture_receipt','accept_receipt']){
   e.issue.body=JSON.stringify({...p,action});const x=validateIssueEvent(env(),e,e.issue)
   assert.equal(x.ownerPolicy,true);assert.equal(x.expectedStateSha,stateSha)
   assert.equal(x.command.type,action==='capture_receipt'?'capture_receipt':'accept')
   assert.equal(x.captureReceipt===true,action==='capture_receipt')
   assert.equal(x.receiptAccept===true,action==='accept_receipt')
   assert.equal(x.command.note,action==='capture_receipt'?note:'PRP_PREMERGE_RECEIPT_V1:'+note)
   for(const bad of [{...p,action,policy_attestation:undefined},{...p,action,expected_state_sha:undefined},{...p,action,receiptEvidenceVerified:true},{...p,action,receipt:{}}]){
    e.issue.body=JSON.stringify(bad);assert.throws(()=>validateIssueEvent(env(),e,e.issue))
   }
 }
})

test('explicit #271 historical accept only admits T-002/T-003/T-006 and pinned source',()=>{
 const e=event(),stateSha='c'.repeat(40),note='PRP_RULESET_ATTESTATION_V1:'+JSON.stringify({expected_state_sha:stateSha})
 const p={...request(),action:'accept_historical_271',task_id:'T-002',expected_version:28,
   claim_id:'11111111-1111-4111-8111-111111111111',pr_number:271,head_sha:'48b3a69232690e7e2fb54a2d92efac02cc512c0e',expected_state_sha:stateSha,policy_attestation:note}
 e.issue.created_at='2026-11-26T08:00:00Z'
 for(const task_id of ['T-002','T-003','T-006']){
   e.issue.body=JSON.stringify({...p,task_id,expected_version:task_id==='T-006'?36:28});const x=validateIssueEvent(env(),e,e.issue)
   assert.equal(x.command.type,'accept');assert.equal(x.historical271,true);assert.equal(x.ownerPolicy,true)
   assert.equal(x.command.note,'PRP_HISTORICAL_271_V1:'+note)
 }
 for(const bad of [{...p,task_id:'T-004'},{...p,task_id:'T-008'},{...p,task_id:'T-006',expected_version:32},{...p,pr_number:446},{...p,head_sha:sha},{...p,expected_version:24},
  {...p,policy_attestation:undefined},{...p,expected_state_sha:undefined},{...p,historical271Verified:true}]){
   e.issue.body=JSON.stringify(bad);assert.throws(()=>validateIssueEvent(env(),e,e.issue))
 }
 e.issue.body=JSON.stringify({...p,action:'accept'})
 assert.equal(validateIssueEvent(env(),e,e.issue).historical271,undefined)
})

test('one-shot historical close ingress requires exact owner event, V49, state SHA, PR and attestation',()=>{
 const e=event()
 e.issue.created_at=new Date().toISOString()
 const p={schema_version:1,action:'close_historical_529',request_id:request().request_id,
 requirement_id:'REQ-20261031-001',worker_id:'close-owner',expected_version:49,
 expected_state_sha:'40548aaf0f53f795f7e763399d215a689d9d3e20',pr_number:529,
 head_sha:'4397169413cd1c43844c7ac21fddc3016e5dfcba',policy_attestation:'PRP_RULESET_ATTESTATION_V1:{}'}
 e.issue.body=JSON.stringify(p)
 const v=validateIssueEvent(env(),e,e.issue)
 assert.equal(v.command.type,'close');assert.equal(v.command.task_id,undefined)
 assert.equal(v.historical529,true);assert.equal(v.ownerPolicy,true)
 assert.throws(()=>validateIssueEvent(env(),e,null),x=>x.code==='INGRESS_OWNER_POLICY_ISSUE_TIME')
 for(const bad of [{...p,expected_version:48},{...p,expected_state_sha:sha},{...p,pr_number:528},
 {...p,head_sha:sha},{...p,task_id:'T-005'},{...p,claim_id:request().request_id},
 {...p,policy_attestation:undefined},{...p,reviewerAuthorized:true}]){
   e.issue.body=JSON.stringify(bad);assert.throws(()=>validateIssueEvent(env(),e,e.issue))
 }
})
