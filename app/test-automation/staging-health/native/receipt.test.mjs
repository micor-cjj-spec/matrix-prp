import { strict as assert } from 'node:assert';
import test from 'node:test';
import { context, digest, submit, validateRequest, seal, review } from './receipt.mjs';

const env={GITHUB_REPOSITORY:'micor-cjj-spec/matrix-prp',GITHUB_REF:'refs/heads/uat/prp-staging-health',
  GITHUB_EVENT_NAME:'push',GITHUB_ACTOR_ID:'123868412',GITHUB_SHA:'a'.repeat(40),GITHUB_RUN_ID:'42',GITHUB_RUN_ATTEMPT:'1'};
const ctx=context(env);
const req=submit(ctx,100);
const sha=x=>digest(JSON.stringify(x)+'\n');
const sample={linux:true,x64:true,kernelReleasePresent:true,isolated:true,observed:110};
const {key,status,receipt}=seal(req,sample,111);
const verify=(s=status,r=receipt,k=key,c=ctx)=>review(req,c,sha(req),k,s,r,120);

test('accept a fixed self receipt without raw host fields',()=>{
  assert.equal(verify().decision,'verified');
  assert.deepEqual(Object.keys(status),['task','query','state']);
  assert.deepEqual(receipt.body.result,sample);
});
test('deny foreign branch, event, actor and commit',()=>{
  for(const bad of [{GITHUB_REF:'refs/heads/main'},{GITHUB_EVENT_NAME:'issue_comment'},
    {GITHUB_ACTOR_ID:'1'},{GITHUB_SHA:'abc'}]) assert.throws(()=>context({...env,...bad}));
});
test('deny changed operations, resource, added data, stale and future requests',()=>{
  for(const bad of [{operation:'other'},{resource:'other'},{target:'other'},{extra:1},{issued:500},{submit:req.task}]){
    const x={...req,...bad};
    assert.throws(()=>validateRequest(x,ctx,sha(x),120));
  }
  assert.throws(()=>validateRequest(req,ctx,sha(req),701));
  assert.throws(()=>validateRequest(req,ctx,'0'.repeat(64),120));
});
test('deny cross-run, attempt and commit replay',()=>{
  for(const bad of [{run:'43'},{attempt:'2'},{sha:'b'.repeat(40)}]){
    assert.throws(()=>verify(status,receipt,key,{...ctx,...bad}));
  }
});
test('deny extra fields, privilege changes and stale observations',()=>{
  for(const bad of [{release:'extra'},{isolated:false},{observed:1},{observed:200}]){
    assert.throws(()=>seal(req,{...sample,...bad},111));
  }
});
test('deny substituted public key, signatures and status/result mixups',()=>{
  assert.throws(()=>verify(status,receipt,seal(req,sample,111).key));
  assert.throws(()=>verify({...status,result:sample}));
  assert.throws(()=>verify({...status,query:req.task}));
  assert.throws(()=>verify(status,{...receipt,signature:'AA=='}));
  assert.throws(()=>verify(status,{...receipt,body:{...receipt.body,completed:112}}));
});
