import { createHash, generateKeyPairSync, randomUUID, sign, verify } from 'node:crypto';
import { appendFileSync, readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const encode = x => Buffer.from(JSON.stringify(x)+'\n');
export const digest = data => createHash('sha256').update(data).digest('hex');
const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const check = ok => { if (!ok) throw new Error('Native self-check evidence rejected'); };
const read = file => {
  const bytes = readFileSync(file);
  check(bytes.length > 0 && bytes.length < 4096);
  const obj = JSON.parse(bytes);
  check(bytes.equals(encode(obj)));
  return obj;
};
const write = (file, obj) => writeFileSync(file,encode(obj),{flag:'wx'});
const output = (name,value) => appendFileSync(process.env.GITHUB_OUTPUT,name+'='+value+'\n');

export function context(env) {
  const {GITHUB_SHA:sha,GITHUB_RUN_ID:run,GITHUB_RUN_ATTEMPT:attempt}=env;
  check(env.GITHUB_REPOSITORY==='micor-cjj-spec/matrix-prp' && env.GITHUB_REF==='refs/heads/uat/prp-staging-health'
    && env.GITHUB_EVENT_NAME==='push' && env.GITHUB_ACTOR_ID==='123868412'
    && /^[a-f0-9]{40}$/.test(sha) && /^[1-9][0-9]{0,19}$/.test(run) && /^[1-9][0-9]*$/.test(attempt));
  return {version:1,run,attempt,sha,target:'github-hosted-ephemeral',operation:'host.info',resource:'self'};
}

export function submit(ctx, now) {
  return {...ctx,task:randomUUID(),submit:randomUUID(),issued:now};
}

export function validateRequest(req,ctx,hash,now) {
  const {task,submit,issued}=req;
  check(uuid.test(task) && uuid.test(submit) && task!==submit && Number.isSafeInteger(issued));
  check(issued<=now+5 && now-issued<=600);
  check(encode(req).equals(encode({...ctx,task,submit,issued})) && hash===digest(encode(req)));
}

export function seal(req, observation, now) {
  const {observed}=observation;
  const expected={linux:true,x64:true,kernelReleasePresent:true,isolated:true,observed};
  check(encode(observation).equals(encode(expected)) && Number.isSafeInteger(observed)
    && observed>=req.issued-5 && observed<=now+5 && now-observed<=60);
  const {privateKey,publicKey}=generateKeyPairSync('ed25519');
  const key=publicKey.export({type:'spki',format:'der'}).toString('base64');
  const status={task:req.task,query:randomUUID(),state:'SUCCEEDED'};
  const body={requestSha256:digest(encode(req)),task:req.task,query:randomUUID(),
    statusSha256:digest(encode(status)),exitCode:0,result:observation,completed:now};
  return {key,status,receipt:{body,signature:sign(null,encode(body),privateKey).toString('base64')}};
}

export function review(req,ctx,hash,key,status,receipt,now) {
  validateRequest(req,ctx,hash,now);
  const {body,signature}=receipt;
  const ids=[req.task,req.submit,status.query,body.query];
  check(ids.every(id=>uuid.test(id)) && new Set(ids).size===4);
  check(encode(status).equals(encode({task:req.task,query:status.query,state:'SUCCEEDED'})));
  const {observed}=body.result;
  check(Number.isSafeInteger(observed) && Number.isSafeInteger(body.completed) && observed>=req.issued-5 &&
    observed<=body.completed+5 && body.completed-observed<=60 && body.completed<=now+5);
  const expected={requestSha256:hash,task:req.task,query:body.query,statusSha256:digest(encode(status)),
    exitCode:0,result:{linux:true,x64:true,kernelReleasePresent:true,isolated:true,observed},completed:body.completed};
  check(encode(receipt).equals(encode({body:expected,signature})));
  const pub=Buffer.from(key,'base64'), sig=Buffer.from(signature,'base64');
  check(pub.length===44 && pub.toString('base64')===key && sig.length===64 && sig.toString('base64')===signature);
  check(verify(null,encode(body),{key:pub,type:'spki',format:'der'},sig));
  return {...ctx,task:req.task,requestSha256:hash,receiptSha256:digest(encode(receipt)),
    publicKey:key,decision:'verified',verifiedAt:now};
}

function main(mode) {
  const now=Math.floor(Date.now()/1000), ctx=context(process.env);
  if (mode==='submit') {
    const req=submit(ctx,now);
    write('request.json',req);
    output('request_sha',digest(encode(req)));
    return;
  }
  const req=read('request.json'), hash=process.env.REQUEST_SHA;
  validateRequest(req,ctx,hash,now);
  if (mode==='validate') return;
  if (mode==='seal') {
    const {status,receipt,key}=seal(req,read('observation.json'),now);
    write('status.json',status);
    write('receipt.json',receipt);
    output('public_key',key);
    return;
  }
  check(mode==='review');
  const report=review(req,ctx,hash,process.env.PUBLIC_KEY,read('status.json'),read('receipt.json'),now);
  write('review.json',report);
  console.log('PASS fixed self read, separate status, signed result, attempt and request binding');
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) main(process.argv[2]);
