#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

uv run --extra dev pytest --cov --cov-report=xml:coverage.xml
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run test:coverage

cd backend
go test -covermode=set -coverpkg=./... -coverprofile=cover.out ./...
# Cada suite informa también de los paquetes que importa. En modo set basta
# una ejecución para cubrir un bloque. Conserva el orden y usa rutas del repo.
module=$(go list -m)
awk -v prefix="$module/" '
  NR == 1 { print; next }
  /\.pb\.go:/ { next }
  {
    if (index($0, prefix) == 1) $0 = "backend/" substr($0, length(prefix) + 1)
    block = $1 " " $2
    if (!(block in hit)) blocks[++n] = block
    hit[block] = hit[block] || $3
  }
  END { for (i = 1; i <= n; i++) print blocks[i], hit[blocks[i]] }
' cover.out > cover.out.tmp
mv cover.out.tmp cover.out
