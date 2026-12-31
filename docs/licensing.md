# Licensing & Attribution

Original Muse Dot contributions, including the generated chime, are licensed under the [Apache License 2.0](../LICENSE). Third-party components retain their own licenses and notices.

## Component-by-Component Review

| Component | Source / Owner | Upstream License | Redistribution Status |
| --- | --- | --- | --- |
| Original Muse Dot code, documentation and chime | This repository | [Apache-2.0](../LICENSE) | Preserve third-party notices for adapted components |
| TECHO5 (`echod` + `native/techo5.patch` base) | [HuskerMinion/techo5](https://github.com/HuskerMinion/techo5) (`7fb1631b…`) | **MIT License** | Preserved in [native/LICENSE](../native/LICENSE) and [native/NOTICE](../native/NOTICE) |
| EchoLocal (upstream ancestor of `echod`) | [ygelfand/echolocal](https://github.com/ygelfand/echolocal) | **MIT License** | Preserved in [native/NOTICE](../native/NOTICE) |
| TECHO5 embedded/linked third-party deps (e.g., `microwakeword`, `diago` MPL-2.0, `sipgo`, `g711`, `go-mp3`, `zeroconf`, `dns`, `qr`, `typesetting`, Home Assistant Voice PE sounds CC-BY 4.0) | Various (see [native/NOTICE](../native/NOTICE)) | MIT / Apache-2.0 / BSD / **MPL-2.0** (`diago`) / CC-BY 4.0 | Notices preserved in [native/NOTICE](../native/NOTICE). Note: binary redistribution of `echod` must also satisfy `diago` MPL-2.0 source availability obligations. |
| Meta Muse Gadget SDK | [meta/muse-gadget-sdk](https://github.com/meta/muse-gadget-sdk) (`04ecfc85…`) | **Apache License 2.0** | Fetched separately at build time (not vendored in this repo) |
| Official `hey_muse` wake-word model (`hey_muse.pte`) & ExecuTorch runner | `meta/muse-gadget-sdk` (`esp32/components/muse_wakeword/`) | **Apache-2.0**; model trained on public-domain, CC0, and CC BY data (see upstream `ATTRIBUTION.md`) | Fetched/built from SDK at build time (not committed to this repo). If prebuilt `hey-muse` binaries are ever distributed, include Apache-2.0 notice and upstream `ATTRIBUTION.md` credits. |
| ExecuTorch / `esp-nn` / `esp-micro-speech-features` (linked into `hey-muse`) | Pulled by SDK `build.sh` | BSD-3-Clause / Apache-2.0 / LLVM-exception / NCSA / MIT | Fetched at build time; include notices if distributing compiled binaries |
| Reproducible notification tone `native/overlay/echod/internal/feature/voice/assets/voice-unavailable.pcm` (24 KB) | Generated locally by [generate_tone.py](../native/overlay/echod/internal/feature/voice/assets/generate_tone.py) using Python stdlib (`math`, `struct`) | Original synthesized asset (no third-party audio/TTS dependencies) | **Cleared.** Replaces the earlier undocumented speech recording. Reproducible byte-for-byte with `python3 native/overlay/echod/internal/feature/voice/assets/generate_tone.py`. |
| Legacy single-word `muse.tflite` / `muse.json` | Previously tracked at repo root | Removed from default branch | **Resolved.** Deleted in favor of the official `hey_muse` runner built from `meta/muse-gadget-sdk`. |
| Alpine Linux `v3.24` packages (installed into chroot at install time) | [alpinelinux.org](https://alpinelinux.org) | Various (MIT, GPL, Apache, etc.) | Not bundled in this repo; downloaded directly on the Dot |

## Note on `native/NOTICE`

[native/NOTICE](../native/NOTICE) is copied verbatim from TECHO5 so all upstream copyright, BSD, Apache, MPL-2.0, and CC-BY notices remain intact. It also lists assets used by TECHO5’s Echo Show, Echo Spot, and Skylight builds that are **not** bundled in this repository.
