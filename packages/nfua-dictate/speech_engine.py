"""On-demand shared speech engine setup in user space (~/.local/share/nfua/speech/venv).

Nothing is bundled in the system package: faster-whisper, CUDA runtime libraries (when NVIDIA's
driver drives a GPU), and Whisper models are downloaded strictly on demand when the user runs
`nfua-dictate --speech-engine` (or `install.py --speech-engine`).
"""
import json
import os
import subprocess
import sys

import wire  # first: finds the library
import settings
from nfua_common import automation

PACKAGES = ["faster-whisper==1.2.1", "numpy"]
CUDA_PACKAGES = ["nvidia-cublas-cu12", "nvidia-cudnn-cu12", "nvidia-cuda-nvrtc-cu12"]


def engine_plan(cpu_only=None):
    """The steps of the shared speech engine's install: [(what, argv)]. GPU wheels only when
    NVIDIA's driver drives a card (nfua_common.gpu.nvidia_present: /proc/driver/nvidia/gpus or a
    0x10de card bound to "nvidia"; $NFUA_GPU_ROOT in tests) unless cpu_only says otherwise. An
    installed nvidia-smi or a stale /dev/nvidiactl alone does not count (audit H-19)."""
    venv = wire.engine_venv()
    py = os.path.join(venv, "bin", "python")
    if cpu_only is None:
        from nfua_common import gpu as gpuinfo
        gpu = gpuinfo.nvidia_present()
    else:
        gpu = not cpu_only
    models = []
    for m in (settings.value("model"), "large-v3-turbo", settings.value("cpu_model")):
        if m not in models:
            models.append(m)
    steps = [("make the venv %s" % venv, ["/usr/bin/python3", "-m", "venv", venv]),
             ("update pip", [py, "-m", "pip", "install", "--upgrade", "pip"]),
             ("faster-whisper%s" % (" + the CUDA 12 libraries" if gpu else " (CPU only)"),
              [py, "-m", "pip", "install"] + PACKAGES + (CUDA_PACKAGES if gpu else []))]
    for m in models:
        steps.append(("download the %s model" % m,
                      [py, "-c", "from faster_whisper.utils import download_model; print(download_model(%r))" % m]))
    return steps


def run(argv, prog="nfua-dictate --speech-engine"):
    """`--speech-engine [--cpu] [--plan]`: create the shared speech engine in user space (no root).
    Downloads ~2.6 GB of packages and 1.6-2.9 GB per model, so it is the user's own action:
    refused from an agent session or test harness (--plan only shows the steps)."""
    steps = engine_plan(cpu_only=True if "--cpu" in argv else None)
    if "--plan" in argv:
        print(json.dumps([{"step": w, "argv": a} for w, a in steps], indent=1))
        return 0
    if automation.in_environ() or os.environ.get("NFUA_HARNESS"):
        print("%s downloads packages and models: run it yourself (--plan shows the steps)" % prog,
              file=sys.stderr)
        return 1
    for what, cmd in steps:
        print("==> " + what, flush=True)
        if subprocess.run(cmd).returncode != 0:
            print("%s: '%s' failed; the old venv (if any) is still used" % (prog, what), file=sys.stderr)
            return 1
    print("done: both Dictation and Voice Commands use %s" % wire.engine_venv())
    return 0
