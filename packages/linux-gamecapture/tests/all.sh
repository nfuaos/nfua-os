#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export NFUA_COMMON="${NFUA_COMMON:-$(cd "${REPO_DIR}/.." && pwd)/nfua-common}"

echo "==> Running C/Vulkan/installer test suite (tests/run_tests.sh)"
bash "${REPO_DIR}/tests/run_tests.sh"

echo "==> Running K1/K2 system stage & packaging tests (tests/test_system_stage.py)"
python3 -B "${REPO_DIR}/tests/test_system_stage.py"

echo "==> ALL tests/all.sh suites PASSED"
