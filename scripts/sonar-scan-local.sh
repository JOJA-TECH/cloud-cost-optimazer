#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

export SONAR_HOST_URL="${SONAR_HOST_URL:-http://localhost:9000}"
: "${SONAR_TOKEN:?Define SONAR_TOKEN con un token de tu servidor local}"
if ! curl -fsS --max-time 10 "${SONAR_HOST_URL%/}/api/system/status" |
    grep -Eq '"status"[[:space:]]*:[[:space:]]*"UP"'; then
  echo "SonarQube aún no está disponible en $SONAR_HOST_URL" >&2
  exit 1
fi

env -u SONAR_TOKEN bash scripts/sonar-coverage.sh
docker run --rm --network host \
  -e SONAR_HOST_URL -e SONAR_TOKEN \
  -v "$PWD:/workspace:ro" -w /workspace \
  sonarsource/sonar-scanner-cli
