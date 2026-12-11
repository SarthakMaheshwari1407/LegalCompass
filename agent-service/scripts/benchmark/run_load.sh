#!/usr/bin/env bash
# Step the request rate up until p95 latency crosses 500 ms (or errors appear).
#
#   bash scripts/benchmark/run_load.sh search  "5 10 20 40 80"
#   bash scripts/benchmark/run_load.sh similar "5 10 20 40"
#
# Needs: the web app built and running on :3100 (npm run build && npx next start -p 3100),
# agent-service with AI_PROVIDER=fake EMBEDDING_PROVIDER=hashing and a high
# AI_RATE_PER_USER_PER_MIN, and 100k synthetic posts loaded (bench_posts.py load).
# Uses the grafana/k6 Docker image. Writes one summary JSON per rate to results/load/.
set -u
TARGET="${1:-search}"
RATES="${2:-5 10 20 40 80}"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/results/load"
# Docker on Windows (Git Bash) needs a Windows path for the volume mount.
MOUNT="$(cd "$OUT" && (pwd -W 2>/dev/null || pwd))"
mkdir -p "$OUT"

printf "| target | requested rps | achieved rps | p50 ms | p95 ms | p99 ms | failed |\n|---|---|---|---|---|---|---|\n"
for RATE in $RATES; do
  SUMMARY="$MOUNT/${TARGET}_${RATE}rps.json"
  MSYS_NO_PATHCONV=1 docker run --rm -i -v "$MOUNT:/out" \
    -e BASE_URL="${BASE_URL:-http://host.docker.internal:3100}" -e TARGET="$TARGET" -e RATE="$RATE" \
    -e DURATION="${DURATION:-30s}" \
    grafana/k6:0.52.0 run --quiet --summary-export "/out/${TARGET}_${RATE}rps.json" - \
    < "$HERE/k6/search_load.js" > /dev/null 2>&1
  python - "$SUMMARY" "$TARGET" "$RATE" <<'PY'
import json, sys
path, target, rate = sys.argv[1:]
m = json.load(open(path))["metrics"]
d = m["http_req_duration{expected_response:true}"] if "http_req_duration{expected_response:true}" in m else m["http_req_duration"]
reqs = m["iterations"]  # excludes the one setup login request
failed = m.get("http_req_failed", {}).get("value", 0)
print(f"| {target} | {rate} | {reqs['rate']:.1f} | {d['med']:.0f} | {d['p(95)']:.0f} | {d['p(99)']:.0f} | {failed:.1%} |")
PY
done
