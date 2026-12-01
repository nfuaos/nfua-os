#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${BUILD_DIR:-${REPO_DIR}/build}"
BIN_DIR="${REPO_DIR}/tests/bin"
mkdir -p "${BIN_DIR}"

export TEST_HARNESS=1

echo "==> Building project targets in ${BUILD_DIR}"
if [ -f "${BUILD_DIR}/CMakeCache.txt" ] && ! grep -Fxq "CMAKE_HOME_DIRECTORY:INTERNAL=${REPO_DIR}" "${BUILD_DIR}/CMakeCache.txt"; then
    rm -rf "${BUILD_DIR}"
fi
CMAKE_GEN=(-G "Unix Makefiles")
if command -v ninja >/dev/null 2>&1; then
    CMAKE_GEN=(-G Ninja)
fi
cmake -S "${REPO_DIR}" -B "${BUILD_DIR}" "${CMAKE_GEN[@]}" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=/usr \
    -DCMAKE_INSTALL_LIBDIR=lib/x86_64-linux-gnu
cmake --build "${BUILD_DIR}" --parallel "$(nproc)"

echo "==> Building tests"
gcc -std=c11 -Wall -Wextra -I"${REPO_DIR}/src" \
    "${REPO_DIR}/tests/test_unit.c" \
    "${REPO_DIR}/src/proc_info.c" \
    "${REPO_DIR}/src/x11_watch.c" \
    -lX11 -lxcb -lXrandr -pthread \
    -o "${BIN_DIR}/test_unit"

gcc -std=c11 -Wall -Wextra -I"${REPO_DIR}/src" -I/usr/include/obs \
    $(pkg-config --cflags libobs) \
    "${REPO_DIR}/tests/test_plugin_load.c" \
    $(pkg-config --libs libobs) \
    -o "${BIN_DIR}/test_plugin_load"

gcc -std=c11 -Wall -Wextra -I"${REPO_DIR}/src" \
    "${REPO_DIR}/tests/test_vklayer.c" \
    -lvulkan -lxcb \
    -o "${BIN_DIR}/test_vklayer"

gcc -std=c11 -Wall -Wextra -shared -fPIC \
    "${REPO_DIR}/tests/mock_privs.c" \
    -ldl \
    -o "${BIN_DIR}/libmock_privs.so"

gcc -std=c11 -Wall -Wextra -I"${REPO_DIR}/src" \
    "${REPO_DIR}/tests/test_security.c" \
    "${REPO_DIR}/src/ipc_client.c" \
    "${REPO_DIR}/src/proc_info.c" \
    -ldl -pthread \
    -o "${BIN_DIR}/test_security"

echo "==> Running unit tests"
"${BIN_DIR}/test_unit"

echo "==> Running installer fake-root tests"
python3 "${REPO_DIR}/tests/test_installer.py"

TEST_RUNTIME_DIR="$(mktemp -d /tmp/gc-test-run-XXXXXX)"
chmod 0700 "${TEST_RUNTIME_DIR}"
XVFB_PID=""
TEST_DISPLAY=""

cleanup() {
    if [ -n "${XVFB_PID}" ]; then
        kill "${XVFB_PID}" 2>/dev/null || true
        wait "${XVFB_PID}" 2>/dev/null || true
    fi
    rm -rf "${TEST_RUNTIME_DIR}"
}
trap cleanup EXIT

echo "==> Running GameCapture_Negotiate privilege/AT_SECURE bailout tests"
run_neg_case() {
    local expected_rc="$1"
    shift
    local rc=0
    env "$@" LD_PRELOAD="${BIN_DIR}/libmock_privs.so" \
        "${BIN_DIR}/test_security" --negotiate "${BUILD_DIR}/libVkLayer_gamecapture.so" || rc=$?
    if [ "${rc}" -ne "${expected_rc}" ]; then
        echo "ERROR: negotiate case ($*) returned ${rc}, expected ${expected_rc}"
        exit 1
    fi
}
run_neg_case 10 GC_TEST_EUID=0 GC_TEST_UID=0 GC_TEST_GID=0 GC_TEST_EGID=0 GC_TEST_AT_SECURE=0
run_neg_case 10 GC_TEST_EUID=1001 GC_TEST_UID=1000 GC_TEST_GID=1000 GC_TEST_EGID=1000 GC_TEST_AT_SECURE=0
run_neg_case 10 GC_TEST_EUID=1000 GC_TEST_UID=1000 GC_TEST_GID=1000 GC_TEST_EGID=1001 GC_TEST_AT_SECURE=0
run_neg_case 10 GC_TEST_EUID=1000 GC_TEST_UID=1000 GC_TEST_GID=1000 GC_TEST_EGID=1000 GC_TEST_AT_SECURE=1
run_neg_case 0  GC_TEST_EUID=1000 GC_TEST_UID=1000 GC_TEST_GID=1000 GC_TEST_EGID=1000 GC_TEST_AT_SECURE=0
echo "test_security --negotiate: ALL PASSED"

echo "==> Running XDG_RUNTIME_DIR UID ownership check"
XDG_RUNTIME_DIR="${TEST_RUNTIME_DIR}" GC_TEST_EUID=65534 \
    LD_PRELOAD="${BIN_DIR}/libmock_privs.so" \
    "${BIN_DIR}/test_security" --uid-dir
echo "test_security --uid-dir: PASSED"

echo "==> Running client SO_PEERCRED tests"
"${BIN_DIR}/test_security" --client-peercred "${BIN_DIR}/libmock_privs.so"

echo "==> Starting private Xvfb on display >= :100"
for d in $(seq 100 120); do
    if [ ! -e "/tmp/.X${d}-lock" ] && [ ! -e "/tmp/.X11-unix/X${d}" ]; then
        Xvfb ":${d}" -screen 0 1280x720x24 -nolisten tcp >/dev/null 2>&1 &
        XVFB_PID=$!
        sleep 0.4
        if kill -0 "${XVFB_PID}" 2>/dev/null; then
            TEST_DISPLAY=":${d}"
            break
        fi
        wait "${XVFB_PID}" 2>/dev/null || true
        XVFB_PID=""
    fi
done

if [ -z "${TEST_DISPLAY}" ]; then
    echo "ERROR: Could not start private Xvfb on :100..:120"
    exit 1
fi

echo "==> Running OBS plugin load, 0600 socket, and 64-client cap test on ${TEST_DISPLAY}"
XDG_RUNTIME_DIR="${TEST_RUNTIME_DIR}" DISPLAY="${TEST_DISPLAY}" "${BIN_DIR}/test_plugin_load" \
    "${BUILD_DIR}/linux-gamecapture.so" "${REPO_DIR}/data"

echo "==> Running OBS plugin server SO_PEERCRED rejection tests on ${TEST_DISPLAY}"
XDG_RUNTIME_DIR="${TEST_RUNTIME_DIR}" DISPLAY="${TEST_DISPLAY}" \
    GC_TEST_PEERCRED_UID=65534 LD_PRELOAD="${BIN_DIR}/libmock_privs.so" \
    "${BIN_DIR}/test_plugin_load" --reject-peercred "${BUILD_DIR}/linux-gamecapture.so" "${REPO_DIR}/data"
XDG_RUNTIME_DIR="${TEST_RUNTIME_DIR}" DISPLAY="${TEST_DISPLAY}" \
    GC_TEST_PEERCRED_FAIL=1 LD_PRELOAD="${BIN_DIR}/libmock_privs.so" \
    "${BIN_DIR}/test_plugin_load" --reject-peercred "${BUILD_DIR}/linux-gamecapture.so" "${REPO_DIR}/data"

echo "==> Preparing isolated layer manifest for Vulkan integration test"
TEST_LAYER_DIR="${BIN_DIR}/implicit_layer.d"
mkdir -p "${TEST_LAYER_DIR}"
sed "s|/usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so|${BUILD_DIR}/libVkLayer_gamecapture.so|g" \
    "${BUILD_DIR}/gamecapture_64.json" > "${TEST_LAYER_DIR}/gamecapture_64.json"

ICD_ARGS=()
if [ -f /usr/share/vulkan/icd.d/lvp_icd.json ]; then
    ICD_ARGS=(env VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json)
fi

echo "==> Running vulkaninfo denylist/silence check"
VK_OUT="$(XDG_RUNTIME_DIR="${TEST_RUNTIME_DIR}" DISPLAY="${TEST_DISPLAY}" \
    VK_IMPLICIT_LAYER_PATH="${TEST_LAYER_DIR}" \
    "${ICD_ARGS[@]}" \
    vulkaninfo --summary 2>&1)"
if printf '%s' "${VK_OUT}" | grep -q 'linux-gamecapture'; then
    echo "ERROR: vulkaninfo produced layer stderr noise"
    exit 1
fi

echo "==> Running Vulkan layer integration test on ${TEST_DISPLAY}"
XDG_RUNTIME_DIR="${TEST_RUNTIME_DIR}" DISPLAY="${TEST_DISPLAY}" \
    VK_IMPLICIT_LAYER_PATH="${TEST_LAYER_DIR}" \
    GAME_CAPTURE_DEBUG=1 \
    "${ICD_ARGS[@]}" \
    "${BIN_DIR}/test_vklayer"

if [ -f /usr/share/vulkan/implicit_layer.d/VkLayer_MESA_device_select.json ]; then
    echo "==> Running chained implicit-layer test with VK_LAYER_MESA_device_select"
    CHAIN_LAYER_DIR="${BIN_DIR}/implicit_layer_chain.d"
    rm -rf "${CHAIN_LAYER_DIR}"
    mkdir -p "${CHAIN_LAYER_DIR}"
    cp "${TEST_LAYER_DIR}/gamecapture_64.json" "${CHAIN_LAYER_DIR}/00_gamecapture_64.json"
    cp /usr/share/vulkan/implicit_layer.d/VkLayer_MESA_device_select.json "${CHAIN_LAYER_DIR}/99_VkLayer_MESA_device_select.json"
    XDG_RUNTIME_DIR="${TEST_RUNTIME_DIR}" DISPLAY="${TEST_DISPLAY}" \
        VK_IMPLICIT_LAYER_PATH="${CHAIN_LAYER_DIR}" \
        GAME_CAPTURE_DEBUG=1 \
        "${ICD_ARGS[@]}" \
        "${BIN_DIR}/test_vklayer"
fi

echo "==> All automated tests PASSED"
