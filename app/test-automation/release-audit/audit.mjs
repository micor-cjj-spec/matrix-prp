// A single public source inventory. No task input, network, server identity or command execution.
import { createHash, createPublicKey, generateKeyPairSync, sign, verify } from 'node:crypto';
import { existsSync, lstatSync, readFileSync } from 'node:fs';
import { networkInterfaces } from 'node:os';
import { strict as assert } from 'node:assert';
import { join } from 'node:path';

const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const encode = x => Buffer.from(JSON.stringify(x) + '\n');
function read(path, max = 65536) {
  const stat = lstatSync(path);
  assert.ok(stat.isFile() && stat.size > 0 && stat.size <= max, 'unexpected input');
  return readFileSync(path);
}

const [role, commit, run, attempt, pin] = process.argv.slice(2);
if (process.platform === 'linux') {
  const expected = { send: 65171, review: 65172, verify: 65173 }[role];
  assert.equal(process.getuid(), expected);
  assert.equal(process.getgid(), expected);
  assert.ok(Object.keys(networkInterfaces()).every(k => k === 'lo'));
  assert.ok(!existsSync('/var/run/docker.sock'));
  assert.ok(!Object.keys(process.env).some(k => /^(GH_|GITHUB_|PRP_)/.test(k)));
  const status = readFileSync('/proc/self/status', 'utf8');
  for (const field of ['CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb']) {
    assert.match(status, new RegExp('^' + field + ':\\s+0+$', 'm'));
  }
  assert.match(status, /^NoNewPrivs:\s+1$/m);
  assert.match(status, /^Seccomp:\s+2$/m);
  const mounts = readFileSync('/proc/self/mountinfo', 'utf8').split('\n').map(l => l.split(' '));
  for (const dir of ['/', '/audit']) {
    assert.ok(mounts.some(m => m[4] === dir && m[5].split(',').includes('ro')));
  }
  console.error('Isolation verified for', role, 'uid', expected);
}
assert.match(commit, /^[0-9a-f]{40}$/);
for (const id of [run, attempt]) assert.match(id, /^[1-9][0-9]{0,19}$/);
const binding = { repository: 'micor-cjj-spec/matrix-prp', commit, run, attempt };
const hold = sha(read('publication-hold.json'));
assert.equal(hold, '8c74fc1861858e18236c8068c1de924185bad33098d88024322c1339b69ff90f');
const inventory = read('closed_uat_bundle.py');
assert.equal(sha(inventory), '533985b6230ed41b3376e8ce3d55f7454d709d3856a5cd862625a9b1639043ea');
const matches = inventory.toString().matchAll(/^    "([a-z_]+\.py)": "([0-9a-f]{64})",?$/gm);
const pins = Object.fromEntries(Array.from(matches, m => [m[1], m[2]]));
const names = Object.keys(pins).sort();
assert.equal(names.length, 14);

function manifest(actual) {
  const files = names.map(name => [name, actual ? sha(read(join('modules', name), 1048576)) : pins[name]]);
  return encode({ type: 'prp-source-inventory-v1', ...binding, hold, files });
}

function statement(digest, reviewer) {
  return encode({ type: 'prp-source-review-v1', ...binding, digest, reviewer, matched: 14 });
}

function checkInventory(input) {
  assert.ok(input.equals(manifest(false)), 'inventory mismatch');
}

function checkReview(input, raw, trusted) {
  checkInventory(input);
  assert.match(trusted, /^[0-9a-f]{64}$/);
  const { publicKey, signature } = JSON.parse(raw.toString());
  assert.ok(raw.equals(encode({ publicKey, signature })), 'noncanonical review');
  const der = Buffer.from(publicKey, 'base64');
  assert.equal(sha(der), trusted, 'different reviewer');
  const key = createPublicKey({ key: der, type: 'spki', format: 'der' });
  assert.equal(key.asymmetricKeyType, 'ed25519');
  const sig = Buffer.from(signature, 'base64');
  assert.ok(sig.length === 64 && sig.toString('base64') === signature &&
            der.toString('base64') === publicKey, 'bad encoding');
  assert.ok(verify(null, statement(sha(input), trusted), key, sig), 'invalid signature');
}

function review(input) {
  checkInventory(input);
  const { publicKey, privateKey } = generateKeyPairSync('ed25519');
  const der = publicKey.export({ type: 'spki', format: 'der' });
  const signature = sign(null, statement(sha(input), sha(der)), privateKey);
  return encode({ publicKey: der.toString('base64'), signature: signature.toString('base64') });
}

if (role === 'send') {
  const input = manifest(true);
  checkInventory(input);
  process.stdout.write(input);
} else if (role === 'review') {
  process.stdout.write(review(read('inventory.json')));
} else if (role === 'verify') {
  const input = read('inventory.json');
  const receipt = read('review.json');
  checkReview(input, receipt, pin);
  // Negative controls on the actual downloaded artifacts.
  const invalid = JSON.parse(receipt.toString());
  const sig = Buffer.from(invalid.signature, 'base64');
  sig[0] ^= 1;
  invalid.signature = sig.toString('base64');
  assert.throws(() => checkReview(input, encode(invalid), pin), /invalid signature/);
  assert.throws(() => checkReview(input, receipt, '0'.repeat(64)), /different reviewer/);
  for (const field of ['commit', 'run', 'attempt', 'files']) {
    const altered = JSON.parse(input.toString());
    altered[field] = null;
    assert.throws(() => checkReview(encode(altered), receipt, pin), /inventory mismatch/);
  }
  process.stdout.write(encode({ ...binding, inventory: sha(input), review: sha(receipt),
    reviewer: pin, verifiedFiles: 14, negativeControls: 6, signatureVerified: true }));
} else {
  throw new Error('unexpected role');
}
