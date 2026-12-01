# linux-gamecapture

Native Linux Game Capture plugin and always-on implicit Vulkan layer.

## Architecture

- **Tier 1 (Vulkan / Proton / DXVK / VKD3D):** `libVkLayer_gamecapture.so` loads as an always-on Khronos implicit Vulkan layer (`DISABLE_GAME_CAPTURE=1` disables it). It stays idle at zero GPU cost and zero render-thread syscalls until OBS activates capture over a Unix domain socket (`$XDG_RUNTIME_DIR/gamecapture.sock`).
- **Tier 2 (OpenGL / Legacy X11 fallback):** When a matched fullscreen, selected, or hotkey-captured X11 window has no Vulkan client attached, the OBS source seamlessly falls back to an internal private `xcomposite_input` source with no process injection (`ptrace` / `LD_PRELOAD` are never used).

## Building

```sh
cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr
cmake --build build
```

For a 32-bit layer-only build:

```sh
cmake -B build32 -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DBUILD_PLUGIN=OFF -DCMAKE_C_FLAGS="-m32"
cmake --build build32
```

## Installing & Uninstalling

```sh
python3 install.py --install
python3 install.py --status
python3 install.py --undo
```

## Configuration & Environment

- `DISABLE_GAME_CAPTURE=1` — disable the implicit Vulkan layer for a process.
- `GAME_CAPTURE_DEBUG=1` — print layer diagnostics to `stderr` (silent by default).
- `GAME_CAPTURE_NAME=<exe>` — override the reported executable name.
- `$XDG_CONFIG_HOME/gamecapture/denylist.txt` (default `~/.config/gamecapture/denylist.txt`) — optional newline-separated list of process names skipped by the implicit layer (`#` starts a comment).

## Testing

```sh
bash tests/all.sh
```

## License

Licensed under the [GNU General Public License v2.0 or later](COPYING) (`GPL-2.0-or-later`).
