#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

export PYTHONDONTWRITEBYTECODE=1
if [[ -n ${COLD_VERIFY_PYTEST:-} ]]; then
    PYTHONPATH="$(dirname -- "$COLD_VERIFY_PYTEST")${PYTHONPATH:+:$PYTHONPATH}" python3 -B "$COLD_VERIFY_PYTEST" -q -rs
else
    python3 -B -m pytest -q -rs
fi
sha256sum -c --quiet SHA256SUMS
bench=$(mktemp -d)
trap 'rm -rf -- "$bench"' EXIT
python3 -B -m coldmemory.bench_v1 --out "$bench/out" >/dev/null
(cd "$bench/out" && sha256sum -c --quiet SHA256SUMS)
cmp "$bench/out/REPORT.md" docs/bench-v1.md
env -u PYTEST_ADDOPTS python3 -B tools/mutation_check.py
