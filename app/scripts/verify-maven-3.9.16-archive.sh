#!/usr/bin/env bash
# Review-only reusable offline verification from historical PR #280.
# Call before extracting or executing an already-downloaded Maven distribution.
set -euo pipefail
if [[ $# != 1 || ! -f "$1" ]]; then
  echo 'usage: bash app/scripts/verify-maven-3.9.16-archive.sh ARCHIVE' >&2
  exit 2
fi
expected='ed41650d42485cfc243fad22158caf9cbb5dc408ce7a09ddb94dd42a019de929ca43065bfa450612cf12bf78b5cafa3884b96c090de326ff590448c933454af3'
actual="$(sha512sum < "$1")"
actual="${actual%% *}"
if [[ "$actual" != "$expected" ]]; then
  echo 'CI_APACHE_MAVEN_3_9_16_SHA512_MISMATCH' >&2
  exit 1
fi
echo 'CI_APACHE_MAVEN_3_9_16_SHA512_VERIFIED=YES'
