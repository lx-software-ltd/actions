#!/bin/bash
# npm audit. A registry outage or a killed process is retried.
# A finding at the audit level fails on the first report.
set -euo pipefail

# libuv's io_uring path raises SIGBUS (exit 135) on hosted runners.
export UV_USE_IO_URING=0

directories="${NPM_AUDIT_DIRECTORIES:?npm-audit: directories are required}"
level="${NPM_AUDIT_LEVEL:-high}"
omit="${NPM_AUDIT_OMIT:-dev}"
sleep_cmd="${NPM_AUDIT_SLEEP:-sleep}"

retryable_failure() {
  local status="$1"
  local log="$2"
  if [ "$status" -ge 128 ]; then
    return 0
  fi
  if [ ! -s "$log" ]; then
    return 0
  fi
  if grep -Eq 'Severity:|severity vulnerability' "$log"; then
    return 1
  fi
  if grep -Eq '503 Service Unavailable|audit endpoint returned an error|ETIMEDOUT|ECONNRESET|EAI_AGAIN|ENOAUDIT|Too Many Requests' "$log"; then
    return 0
  fi
  return 1
}

run_npm_audit() {
  dir="$1"
  attempt=1
  max_attempts=4
  delay=8
  log="$(mktemp)"
  while [ "$attempt" -le "$max_attempts" ]; do
    echo "npm audit (attempt ${attempt}/${max_attempts}) in ${dir}"
    : >"$log"
    set +e
    (cd "$dir" && npm audit --omit="$omit" --audit-level="$level") >"$log" 2>&1
    audit_status=$?
    set -e
    cat "$log"
    if [ "$audit_status" -eq 0 ]; then
      rm -f "$log"
      return 0
    fi
    if retryable_failure "$audit_status" "$log" && [ "$attempt" -lt "$max_attempts" ]; then
      echo "npm audit did not finish; retrying in ${delay}s..."
      "$sleep_cmd" "$delay"
      delay=$((delay * 2))
      attempt=$((attempt + 1))
      continue
    fi
    rm -f "$log"
    return "$audit_status"
  done
  rm -f "$log"
  return 1
}

while IFS= read -r dir; do
  dir="${dir%$'\r'}"
  if [ -z "$dir" ]; then
    continue
  fi
  if [ ! -f "$dir/package.json" ]; then
    echo "npm-audit: $dir has no package.json" >&2
    exit 1
  fi
  run_npm_audit "$dir"
done << EOF
$directories
EOF
