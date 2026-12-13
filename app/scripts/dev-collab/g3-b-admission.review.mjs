// INERT REVIEW ONLY. Not a workflow, trusted collector or authority.
// Synthetic facts are never operational evidence. No network or writes.
function evaluateInternal(policy,s) {
  // Pure advisory oracle. All facts require a future independently trusted collector.
  const deny=reason=>({eligible:false,reason,mergeAuthorized:false,productionAuthorized:false});
  const hex=x=>typeof x==="string"&&/^[0-9a-f]{40}$/.test(x);
  const id=x=>Number.isSafeInteger(x)&&x>0;
  const same=(a,b)=>a.repositoryId===b.repositoryId&&a.pr===b.pr&&a.base===b.base&&a.head===b.head&&a.tree===b.tree&&a.source===b.source;
  if(!policy||!s||!s.candidate||!s.approval||!s.review||!s.ci||!s.protection) return deny("missing");
  const {candidate:c,approval:a,review:v,ci,protection:p}=s;
  if(!id(policy.repositoryId)||!id(policy.ownerId)||!id(c.pr)||!hex(c.base)||!hex(c.head)||!hex(c.tree)||c.repositoryId!==policy.repositoryId||c.headRepositoryId!==policy.repositoryId||c.baseRef!=="main"||c.state!=="open"||c.draft!==false||c.base!==s.currentMain) return deny("candidate");
  if(!Array.isArray(policy.allowedSources)||!policy.allowedSources.includes(c.source)||c.source==="main") return deny("source");
  if(!id(a.issueId)||a.authorId!==policy.ownerId||a.senderId!==policy.ownerId||a.eventType!=="issues.opened"||a.currentState!=="open"||a.eventMatchesCurrent!==true||a.revoked!==false||a.consumed!==false||a.scope!=="source-only"||!same(c,a)) return deny("approval");
  if(!Number.isSafeInteger(s.now)||!Number.isSafeInteger(a.issued)||!Number.isSafeInteger(a.expires)||!Number.isSafeInteger(policy.maxApprovalSeconds)||policy.maxApprovalSeconds<=0||a.issued>s.now||a.expires<=s.now||a.expires-a.issued>policy.maxApprovalSeconds) return deny("approval-time");
  if(!same(c,v)||v.technical!=="pass"||v.security!=="pass"||v.unresolved!==0||v.changesRequested!==false||v.independenceDisclosed!==true||v.independentTechnicalReview!==true) return deny("review");
  if(!same(c,ci)||ci.state!=="completed"||ci.conclusion!=="success"||!hex(ci.checkout)||ci.checkoutTree!==c.tree||!Array.isArray(ci.checkoutParents)||ci.checkoutParents.length!==2||ci.checkoutParents[0]!==c.base||ci.checkoutParents[1]!==c.head||!id(ci.runId)||!id(ci.attempt)||!id(ci.workflowId)||ci.workflowId!==policy.ciWorkflowId||ci.latest!==true||!Array.isArray(ci.jobs)||!Array.isArray(ci.companions)||!Array.isArray(policy.requiredJobs)||!Array.isArray(policy.requiredCompanions)||policy.requiredJobs.length===0) return deny("ci");
  const complete=(expected,actual)=>expected.every(n=>typeof n==='string'&&n.length>0)&&actual.every(x=>x&&typeof x.name==='string')&&new Set(expected).size===expected.length&&new Set(actual.map(x=>x.name)).size===actual.length&&actual.length===expected.length&&expected.every(n=>actual.some(x=>x.name===n&&x.conclusion==="success"));
  if(!complete(policy.requiredJobs,ci.jobs)||!complete(policy.requiredCompanions,ci.companions))return deny("ci-inventory");
  if(p.mainProtected!==true||p.prRequired!==true||p.forcePushDenied!==true||p.noBypass!==true||p.squashOnly!==true||p.holdUnchanged!==true) return deny("protection");
  return {eligible:true,reason:"advisory-only",mergeAuthorized:false,productionAuthorized:false};
}

export function evaluate(policy,s) {
  try { return evaluateInternal(policy,s); }
  catch { return {eligible:false,reason:"malformed",mergeAuthorized:false,productionAuthorized:false}; }
}
