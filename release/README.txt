NFUA OS 26.04 Beta 4.0 (26.04-beta4.0, amd64)
=============================================

Images: nfua-os-26.04-beta4.0-amd64.iso, nfua-os-nvidia-26.04-beta4.0-amd64.iso

Disclaimer:
  NFUA OS is an independent distribution based on Ubuntu 26.04 LTS and is
  not affiliated with, endorsed by, or sponsored by Canonical Ltd. Ubuntu is
  a registered trademark of Canonical Ltd.

Verification (Signing Key Primary Fingerprint: DEF017D6768B0C7F5D277037815B6BD88CD315D2):
  curl -LO https://pub-ea976d6a36654a42802198bcc9d3f1ef.r2.dev/26.04-beta4.0/NFUA-RELEASE-KEY.asc
  gpg --import NFUA-RELEASE-KEY.asc
  gpg --verify SHA256SUMS.asc SHA256SUMS
  sha256sum -c --ignore-missing SHA256SUMS

Writing a USB drive (replace /dev/sdX with your target USB block device):
  dd if=<image>.iso of=/dev/sdX bs=4M status=progress oflag=sync

Third-party software, repositories, and licences:
  - Mozilla Firefox (package `firefox`) is installed from Mozilla's official
    APT repository (https://packages.mozilla.org) under the MPL-2.0 licence.
  - NVIDIA variant images (`nfua-os-nvidia-*`) include proprietary NVIDIA
    graphics driver components subject to the NVIDIA Driver License
    Agreement. See NVIDIA-LICENSE.txt alongside the image (and in the ISO
    root) for the complete unmodified license text.
  - Ubuntu `multiverse` / `restricted` non-free components included in base
    images: `unrar`, `7zip-rar`, `intel-media-va-driver-non-free`,
    `linux-firmware`, `intel-microcode`, and `amd64-microcode`.
  - Flatpak is configured with the upstream Flathub remote
    (https://dl.flathub.org/repo/flathub.flatpakrepo); third-party Flatpak
    applications remain governed by their respective upstream licences.
  - Official APT channel: https://dl.nfuaos.org/apt-rust (Suite: resolute, Component: main).

Source availability and licensing:
  Corresponding source archives: https://pub-ea976d6a36654a42802198bcc9d3f1ef.r2.dev/26.04-beta4.0/sources/
  See GPL-SOURCE-OFFER.txt for source bundle details and the written source
  offer for copyleft binaries. NFUA OS first-party code is released under
  The Unlicense and NFUA OS artwork under CC0 1.0, unless a package's
  /usr/share/doc/<package>/copyright says otherwise (e.g. linux-gamecapture
  under GPL-2.0-or-later and bundled Fluent UI icons under MIT).
