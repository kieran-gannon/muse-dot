# Known Issues & Limitations

This page documents observed issues honestly using four categories:

- **Confirmed bug** — reproducible defect in Muse Dot or its integration.
- **Mitigated** — real issue with active filtering/workarounds in place, not eliminated.
- **Upstream limitation** — behavior controlled by Meta Muse cloud, the SDK, TECHO5, or Echo Dot hardware.
- **Unverified concern** — plausible risk or edge case not yet systematically measured.

Where root causes have not been proven, they are stated as unknown or under investigation.

---

### 1. Background conversations can cause unwanted interruptions
- **Status:** Mitigated
- **Symptoms:** TV, music, or nearby people speaking during a reply can interrupt playback or enter the active Muse call.
- **Current understanding:** `duplex/mic.go` pauses AEC adaptation on likely overlapping speech and `duplex/voice.go` uses a post-leveler RMS speech gate requiring stronger sustained onset during playback. Equal-volume or close background voices still pass the gate.
- **Workarounds:** Lower ambient TV/music volume near the Dot, use the physical mute switch when not talking, or temporarily disable full-duplex mode ([configuration.md](configuration.md#toggling-full-duplex-mode)).

### 2. Speaker identification is not implemented
- **Status:** Upstream limitation / Design limitation
- **Symptoms:** Anyone within earshot can wake the Dot, interrupt a call, or invoke the five local Dot commands.
- **Current understanding:** Neither `hey-muse` nor the speech gate performs speaker recognition or voiceprint matching.
- **Workarounds:** Do not rely on voice identity for access control. Use the mute switch when you want the Dot inactive.

### 3. Wake-word detection can occasionally require repetition
- **Status:** Upstream limitation
- **Symptoms:** Saying “Hey Muse” from across the room, quietly, or over noise sometimes fails to trigger the listening tone.
- **Current understanding:** On small synthetic tests, `hey-muse` detected 19/20 “Hey Muse” clips. Real-room performance depends on distance, acoustics, and the SDK’s internal threshold, which TECHO5’s slider cannot adjust.
- **Workarounds:** Speak slightly louder/clearer toward the Dot or press the physical Action button to start a turn.

### 4. Similar-sounding phrases can trigger false activations
- **Status:** Confirmed / Upstream limitation
- **Symptoms:** Phrases such as “Hey news” can activate the detector and stream subsequent room speech to Muse.
- **Current understanding:** On synthetic checks, `hey-muse` fired on 5/5 “Hey news” clips and 0/15 “Muse”, “Play music”, or “Alexa” clips. Detection thresholds are embedded in the SDK runner.
- **Workarounds:** Use the mute switch in quiet/private settings or press Action to stop an unwanted activation.

### 5. Occasional unexpected voice call disconnections
- **Status:** Unverified concern / Mixed (cloud, network, and timeout behavior)
- **Symptoms:** An open full-duplex call occasionally ends before the user says goodbye (seen in logs as `duplex ended` or `duplex device disconnected`).
- **Current understanding:** Calls can end due to Muse cloud disconnects, Wi-Fi hiccups, the SDK’s 6 s initial speech / 20 s idle / 30 min max timeouts, speaker queue overflow (> 0.5 s buffered), slow mic writes, mute/alarm preemption, or an external call taking over the Muse session.
- **Workarounds:** Wake again with “Hey Muse” or the Action button. BusyBox `init` restarts `duplex.py` automatically if the process itself exits.

### 6. Occasional clipping of the final spoken word
- **Status:** Mitigated
- **Symptoms:** The very end of a reply could previously be cut off when Muse ended a call.
- **Current understanding:** The SDK issues cleanup `flush()` calls during teardown. `duplex/duplex.py` now ignores flushes after `call.reason` is set so accepted audio plays out before `0` closes playback. Rare clipping remains possible if a reply truncates upstream or hits hardware drain timing.
- **Workarounds:** Ask Muse to repeat the last sentence if clipped. Report reproducible cases with `/run/muse-duplex.log` response/flush counts (no audio).

### 7. Variable response latency
- **Status:** Upstream limitation
- **Symptoms:** Time to first spoken word varies between turns; tool-assisted replies pause longer.
- **Current understanding:** Speech synthesis, reasoning, and tool execution happen in Meta Muse’s cloud, so latency depends on internet round-trip time, cloud load, and whether Muse invokes tools.
- **Workarounds:** None locally; standard fallback (`127.0.0.1:8792`) uses larger packets for long replies and can pause between chunks on slow tool calls.

### 8. Echo cancellation limitations
- **Status:** Mitigated / Hardware & DSP limitation
- **Symptoms:** Low-level interruptions can be suppressed, especially early in playback (`far <= 32` warm-up frames), or residual echo at high volume can leak through.
- **Current understanding:** `duplex/mic.go` holds off overlap detection during the first 32 far-end frames while the filter adapts to the room path. Changing speaker volume, moving the Dot, or reflective surfaces affect cancellation quality. Thresholds were tuned on one unit/room and have not been broadly validated across rooms.
- **Workarounds:** Keep `microphone.cancel: true` and avoid placing the Dot directly inside a resonant enclosure or tightly against walls.

### 9. Speaker loudness limitations
- **Status:** Hardware limitation (partially mitigated)
- **Symptoms:** Full-duplex Muse replies can sound quieter than desired at lower steps or hit compression/limiting at maximum volume.
- **Current understanding:** The Echo Dot 2 has a small internal speaker and a vendor limiter. Muse Dot applies TECHO5’s `media.Louder` compressor (+up to 8 dB) and an isolated top curve above step 16 (+8 dB limiter input at step 30), so further increases depend on the hardware limiter.
- **Workarounds:** Set speaker volume near step 24–30 via voice (`dot.volume`) or TECHO5; Bluetooth/external speakers are untested with the isolated curve.

### 10. Muse mobile notification behavior
- **Status:** Upstream limitation
- **Symptoms:** Starting a voice call from the Dot can send notifications or interact with active call state on the Muse mobile app, and may replace an active phone call.
- **Current understanding:** Controlled by Meta Muse’s cloud call lifecycle; Muse Dot uses the SDK’s standard `VoiceCall` session and does not suppress mobile notifications.
- **Workarounds:** Manage notification preferences in the Muse mobile app.

### 11. Phone-based action approvals
- **Status:** Upstream limitation
- **Symptoms:** Certain Muse actions or connected tools still require manual confirmation in the Muse phone app and cannot be completed purely by voice on the Dot.
- **Current understanding:** Approval prompts are enforced by Meta Muse’s backend/app security model and are outside the SDK device bridge.
- **Workarounds:** Approve sensitive actions in the Muse app when prompted.

### 12. Spoken goodbye reliability
- **Status:** Upstream limitation
- **Symptoms:** Saying “goodbye” sometimes fails to close the call immediately or triggers a conversational farewell while leaving the call open until idle timeout.
- **Current understanding:** `remote_stop` is decided by Meta Muse cloud intent detection, not a local keyword matcher in `duplex.py`.
- **Workarounds:** Wait for the 20 s idle timeout, or press the physical Action or mute button to end the call immediately.

### 13. Dependence on Muse cloud availability
- **Status:** Upstream limitation
- **Symptoms:** Voice queries, wake-word follow-ups, and spoken timer/alarm requests fail during internet outages or Muse service disruptions; **existing** local timers and alarms continue to ring offline.
- **Current understanding:** All speech recognition, reasoning, and TTS run in Meta Muse’s cloud. Already-accepted alarms/timers execute locally inside TECHO5.
- **Workarounds:** Local Action button stops ringing alarms offline. Check `dot.list` once connectivity returns if a request timed out.

### 14. Potential incompatibilities with future SDK or firmware releases
- **Status:** Unverified concern / Upstream dependency risk
- **Symptoms:** Updating TECHO5 or `meta/muse-gadget-sdk` without updating patches can break `native/techo5.patch`, Go overlays in `wake/build-daemon.py`, `hey-muse` builds, or Muse cloud protocol compatibility.
- **Current understanding:** Builds are intentionally pinned to TECHO5 `7fb1631b3c5760fb09edf8d9526edd33a784d856` and SDK `04ecfc85d6fa0ace66248d7dc781fc690ac39f21`. Cloud-side protocol changes could eventually require SDK updates.
- **Workarounds:** Do not auto-update TECHO5 or the SDK in place. Test version bumps against Go/Python unit tests and keep `/data/rootdot/muse-rollback/` intact ([upgrading.md](upgrading.md)).

### Other Minor Observed Issues
- **Default timezone (`America/New_York`):** Defaults to `America/New_York` for backwards compatibility; configurable via `MUSE_DOT_TIMEZONE`, line 3 of `/etc/muse-dot-controls.conf`, and `controls/define.py --timezone` (see [configuration.md](configuration.md#changing-the-timezone)).
- **Single-device validation:** Second-device clean fresh install from `docs/installation.md` has not yet been tested end-to-end.
- **Power loss during timers/alarms:** Local delivery after a power cut is not guaranteed if the clock is invalid before NTP sync.
- **Single `BrokenPipeError` in `muse-voice.log`:** Observed once during earlier testing when a client closed a fallback request early; no persistent failure resulted.
- **Archived notice in `muse-duplex.log`:** The upstream CA bundle triggers a non-fatal warning about retired `emSign` roots inside the system trust store (`muse-ca.pem`).
