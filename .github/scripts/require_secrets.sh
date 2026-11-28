#!/usr/bin/env bash
# Checks that each named environment variable is set, not blank and, when a pattern is
# given, matches it: `require_secrets.sh NAME NAME='^regex$' ...`. Prints only names and
# verdicts, never a value, so a check-secrets run can say what is wrong in a public log.
set -euo pipefail

failed=0
for spec in "$@"; do
  name="${spec%%=*}"
  pattern=""
  [ "$spec" = "$name" ] || pattern="${spec#*=}"
  value="${!name-}"
  if [ -z "${value//[[:space:]]/}" ]; then
    echo "::error title=check-secrets::$name is missing or empty."
    failed=1
  elif [ -n "$pattern" ] && ! [[ "$value" =~ $pattern ]]; then
    echo "::error title=check-secrets::$name is set but does not have the expected form."
    failed=1
  else
    echo "$name: ok"
  fi
done
exit "$failed"
