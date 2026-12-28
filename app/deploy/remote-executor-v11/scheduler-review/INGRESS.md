# Host task ingress boundary — review proposal

The previously accepted V1.1 SSH relay is unchanged: its workflow and
receiver accept the old V1.1 namespace, not the scoped host-task namespace.
Do not broaden the forced command or reuse its key as a host execution
credential. A separate unprivileged acquisition boundary can reuse the
existing fixed GitHub API metadata reader.

This change implements exact-comment acquisition only. It rejects root,
wrong routes, edited or stale comments, non-owner actors and wrong
namespaces. Output is acquisition data, not authoritative webhook evidence.
The existing host_ingress adapter must independently re-fetch and verify
the exact comment and CMS grant before admitting a fixed-scope operation.
There is no listener, timer, installation, key, credential, result publisher,
or execution entrypoint in this PR.

## Acquisition identity

Before each exact-comment lookup the collector checks the calling Linux
thread. Its real, effective, saved and filesystem IDs must agree within each
of UID and GID, and must be nonzero. Supplementary groups must be empty or
contain only the primary group. All five capability sets, including the
bounding set, must be empty. The thread must have NoNewPrivs set.

The check uses a bounded read of [thread status](https://man7.org/linux/man-pages/man5/proc_thread-self.5.html)
and the [Linux proc fields](https://docs.kernel.org/filesystems/proc.html).
Missing, malformed or ambiguous evidence blocks acquisition before lookup.
An ordinary non-root login may still have a nonempty bounding set.

This check is local to `acquire_exact`. Pure event projection has no network
side effects. Trusted admission, the dispatcher and the manual receipt job
have different trust boundaries. This guard neither grants access to the
host store nor verifies filesystem, network or service isolation. Keep those
controls independent and leave the legacy relay closed.

## Privileged admission stays offline

The general admission adapter has no GitHub reader. Its lookup binding is
empty outside tests. The only evidence-aware adapter is the read-only
pilot. Neither an event field nor an environment variable can authorize
the request. Missing approval or missing verification stops the pilot.

## Separately reviewed, one-job acceptance

The following contracts describe library boundaries for the non-production
`host.info/self` pilot. No listener, automatic dispatch or service is installed.

* **Independent observation.** A separate restricted reviewer re-reads the
  fixed issue and exact comment. It checks the route, author and timestamps.
  A dedicated CMS identity signs only domain-separated metadata, including
  the purpose, exact comment ID, creation time and SHA-256 of the body.
  The signed record contains no comment body. It expires after 30 seconds.
  A reviewer is a separate trust anchor. A compromised reviewer could lie
  about a read. Keep its key away from the collector, host and publisher.
* **Local approval.** The offline host uses the existing protected configuration
  directory and file checks. The public review pin is `readonly-reviewer.crt`
  (0444). A local operator controls `readonly-approval.json` (0600). It binds
  version 1, action, requestId, jobId, taskId, grantId, commentId, bodySha256,
  issuedAt and expiresAt for one exact encrypted comment. The window is at most
  240 seconds. Each action needs its own decision. An observation cannot create
  an approval or prove that chat approval occurred.
* **Admission.** The signed observation and the collected event must match.
  The host separately checks the verifier identity against the recipient,
  signer, approver and reply identities. The existing transport still validates
  the encrypted request, owner, grant and replay records. The adapter limits
  actions to submit, status and result for the fixed manifest. It rechecks
  the local approval, pin, lease and observation before and after opening
  the store. There is no fallback to a network lookup or to broader operations.
* **Confirmation.** Each receipt uses the existing separately approved
  [manual handoff](../uat-receipt-bot.md). Publication must precede the
  original staging deadline. A later independent observation can confirm a
  timely publication even after restart. Missing or conflicting evidence
  leaves the claim unresolved. Never repeat a send or a submission.
* **Recipient.** The recipient checks three fresh readbacks with separately
  pinned reviewer and signer certificates. The evidence must cover distinct
  comments and requests for the same job, grant, task and reply identity.
  The expected states are queued, successful without result, and successful
  with result. The completion report contains only a count and state.

The offline tests simulate the APIs and local trust inputs. Before any
real use, separately review the service identities, process confinement,
key separation, private storage and revocation. This code leaves existing
service permissions and production publication controls untouched.
