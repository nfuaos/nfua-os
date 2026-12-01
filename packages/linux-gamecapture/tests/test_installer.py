import os
import subprocess
import tempfile
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
INSTALL_PY = REPO_DIR / "install.py"


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "fakeroot"
        home = Path(tmp) / "fakehome"
        root.mkdir()
        home.mkdir()

        # Seed mock legacy files to verify backup + restore
        legacy_json = root / "usr/share/vulkan/implicit_layer.d/obs_vkcapture_64.json"
        legacy_so = root / "usr/lib/x86_64-linux-gnu/obs-plugins/linux-vkcapture.so"
        legacy_json.parent.mkdir(parents=True, exist_ok=True)
        legacy_so.parent.mkdir(parents=True, exist_ok=True)
        legacy_json.write_text('{"legacy": true}', encoding="utf-8")
        legacy_so.write_bytes(b"LEGACY_PLUGIN_BYTES")

        env = os.environ.copy()
        env["TEST_HARNESS"] = "1"
        env["GC_TEST_HOME"] = str(home)

        subprocess.run(
            ["python3", str(INSTALL_PY), "--root", str(root), "--install"],
            env=env,
            check=True,
        )

        assert (root / "usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so").exists()
        assert (root / "usr/share/vulkan/implicit_layer.d/gamecapture_64.json").exists()
        assert (root / "usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so").exists()
        assert (root / "usr/share/obs/obs-plugins/linux-gamecapture/locale/en-US.ini").exists()
        assert (home / ".config/gamecapture/denylist.txt").exists()
        assert not legacy_json.exists()
        assert not legacy_so.exists()

        subprocess.run(
            ["python3", str(INSTALL_PY), "--root", str(root), "--status"],
            env=env,
            check=True,
        )

        subprocess.run(
            ["python3", str(INSTALL_PY), "--root", str(root), "--undo"],
            env=env,
            check=True,
        )

        assert not (root / "usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so").exists()
        assert not (root / "usr/share/vulkan/implicit_layer.d/gamecapture_64.json").exists()
        assert not (root / "usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so").exists()
        assert legacy_json.read_text(encoding="utf-8") == '{"legacy": true}'
        assert legacy_so.read_bytes() == b"LEGACY_PLUGIN_BYTES"

    print("test_installer: ALL PASSED")


if __name__ == "__main__":
    main()
