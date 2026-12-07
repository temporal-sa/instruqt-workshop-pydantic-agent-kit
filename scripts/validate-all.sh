#!/bin/bash
# Top-level CI validation gate for the VendorGate workshop repository.
#
# Runs:
#   1. Full pytest unit & integration suite (uv run --python 3.13 pytest -v)
#   2. Static Instruqt UX & README-to-assignment sync validator
#   3. Full 6-challenge deterministic end-to-end smoke test
#
# Usage:
#   ./scripts/validate-all.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
START_TS="$(date +%s)"

cd "${REPO_ROOT}"

echo "================================================================"
echo " [1/3] Running pytest suite (uv run --python 3.13 pytest -v)"
echo "================================================================"
uv run --python 3.13 pytest -v

echo ""
echo "================================================================"
echo " [2/3] Running Instruqt UX & README sync validator"
echo "================================================================"
uv run --python 3.13 python scripts/validate_instruqt_ux.py

echo ""
echo "================================================================"
echo " [3/3] Running full 6-challenge deterministic smoke test"
echo "================================================================"
"${SCRIPT_DIR}/smoke-test.sh"

ELAPSED="$(( $(date +%s) - START_TS ))"
echo ""
echo "================================================================"
echo " ALL VALIDATION GATES PASSED in ${ELAPSED}s."
echo "================================================================"
