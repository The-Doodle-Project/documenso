#!/usr/bin/env bash
# Runs the tests of our patches on a patched source tree, those that need a database too. CI runs it in the `patches`
# job. A skipped test and a missing test both fail the run: a green that ran nothing proves nothing.
#
#   NEXT_PRIVATE_DATABASE_URL=postgresql://… fork/test.sh <patched source, after npm ci>
#
# The database must be an empty throwaway Postgres 17. The tests write to it and erase from it. NEVER a real one.
set -euo pipefail

src="$(cd "${1:?usage: fork/test.sh <patched source>}" && pwd)"
: "${NEXT_PRIVATE_DATABASE_URL:?an empty throwaway Postgres}"

# How many tests there are. Raise them with every patch that adds tests; lower them only when tests go on purpose.
LIB_TESTS=560
SIGNING_TESTS=6
NODE_TESTS=14
# Four tests in insert-page-overlay.test.ts are skipped by upstream until a library is updated. No other skip is allowed.
LIB_SKIPPED=4

# Placeholders, for this run only.
export RUN_DATABASE_TESTS=1 NEXT_PRIVATE_DIRECT_DATABASE_URL="$NEXT_PRIVATE_DATABASE_URL"
export NEXT_PUBLIC_WEBAPP_URL=http://localhost:3000 NEXTAUTH_SECRET=test
export NEXT_PRIVATE_ENCRYPTION_KEY=test-only-test-only-test-only-01 NEXT_PRIVATE_ENCRYPTION_SECONDARY_KEY=test-only-test-only-test-only-02
export NEXT_PUBLIC_UPLOAD_TRANSPORT=database NEXT_PRIVATE_DELETED_SERVICE_ACCOUNT_EMAIL=deleted-account@documenso.com
export NEXT_PRIVATE_SIGNING_TRANSPORT=local NEXT_PRIVATE_SIGNING_LOCAL_FILE_PATH="$src/apps/remix/example/cert.p12"
export PATH="$src/node_modules/.bin:$PATH"

out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT

check() { # check <name> <expected> <passed> <failed or skipped, without the known skips>
  echo "==> $1: $3 passed, $4 failed or skipped, $2 expected"
  if (($4 != 0 || $3 < $2)); then
    echo "!! $1: every test must run and pass, and none may disappear (see the numbers in fork/test.sh)" >&2
    return 1
  fi
}

run_vitest() { # run_vitest <package> <expected> [known skips]
  local passed other rc=0
  # From apps/remix, where the app itself runs: some code reads files relative to it. One file at a time, because the
  # database tests share one database.
  (cd "$src/apps/remix" && vitest run --root "$src/packages/$1" --no-file-parallelism --testTimeout=30000 \
    --reporter=default --reporter=json --outputFile.json="$out/$1.json") || rc=$?
  read -r passed other < <(node -e '
    const r = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8"));
    const broken = r.testResults.filter((f) => f.status !== "passed" && f.assertionResults.length === 0).length;
    console.log(r.numPassedTests, r.numTotalTests - r.numPassedTests + broken);
  ' "$out/$1.json")
  check "$1" "$2" "${passed:-0}" "$((${other:-1} - ${3:-0}))" || return 1
  # For example an error outside of a test.
  ((rc == 0)) || { echo "!! $1: vitest ended with $rc" >&2; return 1; }
}

# The mails need the compiled translations, which are not in git.
(cd "$src" && lingui compile | tail -n 1)
prisma migrate deploy --schema "$src/packages/prisma/schema.prisma" | tail -n 1

failed=0
run_vitest signing "$SIGNING_TESTS" || failed=1
run_vitest lib "$LIB_TESTS" "$LIB_SKIPPED" || failed=1

(cd "$src" && node --test --test-reporter=tap docker/*.test.mjs docker/otel/*.test.mjs) | tee "$out/node.tap" || true
count() { sed -nE "s/^# $1 ([0-9]+)\$/\1/p" "$out/node.tap"; }
passed="$(count pass)"; total="$(count tests)"
check "docker scripts" "$NODE_TESTS" "${passed:-0}" "$((${total:-1} - ${passed:-0}))" || failed=1

exit "$failed"
