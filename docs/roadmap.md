# Roadmap

Planned improvements after `v0.1.0` (no dates promised):

- **Second-device clean install test:** Validate the full fresh-install guide end-to-end on a second rooted Echo Dot 2 (`RS03QR`) and automate remaining manual steps.
- **Unified fresh + duplex installer:** Combine standalone setup and permanent full-duplex installation behind one reproducible workflow while keeping existing-device upgrades safe.
- **Improved interruption & AEC tuning:** Gather measurements across more rooms, volumes, and TV/music noise conditions to refine `duplex/mic.go` and `duplex/voice.go` thresholds.
- **CI automation:** Add GitHub Actions checks for Python unit tests, shell syntax checks, markdown link checks, and secret scanning.
- **License adoption:** Choose and add a root `LICENSE` file for original Muse Dot code once approved.
- **SDK / TECHO5 tracking:** Periodically evaluate and test newer pinned revisions of TECHO5 and `meta/muse-gadget-sdk`.
- **CA bundle refresh helper:** Document or script safe periodic updates of `/data/rootdot/muse/root/etc/muse-ca.pem`.
