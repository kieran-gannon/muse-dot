# Muse Dot

Say **Muse**, wait for the listening tone, then ask your question. Use the wake word again for the next question. The Action button can also start a turn.

## How it works

- A custom openWakeWord classifier runs on the Echo Dot 2 under TECHO5. Only the word **Muse** is enabled. The device handles microphone capture, end-of-speech detection, the LED ring and speaker.
- The existing RootDot audio adapter posts one 16 kHz mono PCM utterance over Tailscale. No transcript or trigger phrase is required. A false wake can send unintended speech to Muse.
- The mini PC resamples to 24 kHz and starts a native [Muse Linux SDK voice call](https://github.com/meta/muse-gadget-sdk/tree/04ecfc85d6fa0ace66248d7dc781fc690ac39f21/linux). It streams PCM back to the Dot as the SDK writes its reply to a private RAM-backed WAV. The first packet normally contains one second of speech, enough to start playback with the Dot’s 650 ms buffer. TECHO5 accepts at most 32 audio packets, so the relay uses larger packets for longer replies and reserves the last packet for the remaining audio. Clients that omit the NDJSON Accept header receive a buffered response. A call can replace another active Muse call. No OpenRouter speech or text service participates.
- The physical Home Link stays available to Muse for home skills. This voice path requires the mini PC, its paired SDK service and network connectivity. The previous local voice tools are no longer invoked by speech. Existing native schedules remain on the Dot.

## Deployment notes

This requires the patched RootDot TECHO5 firmware with the authenticated audio adapter. The device configuration still calls its transport mode `hermes`. It connects directly to the native voice endpoint.

1. Pair the Linux SDK on a Bluetooth LE mini PC with a dedicated non-admin command account. Tested with SDK revision `04ecfc85d6fa0ace66248d7dc781fc690ac39f21`. The SDK can run commands as that account. Use a private 64-character random hex bearer key in `/etc/muse-dot.key` (mode 0600).
2. Run `bash install-voice.sh HOST_TAILSCALE_IP DOT_TAILSCALE_IP` as root from a trusted directory containing `voice.py`. The dynamic service user receives pairing and identity via systemd credentials. The path unit refreshes these when pairing changes. Restrict TCP 8792 to the Dot on Tailscale. The SDK account must have exactly one leased Muse VM.
3. Back up state and init settings. Check for active or imminent alarms. Place the obsolete single-word `muse.json` and `muse.tflite` (removed from the main branch; see Git history if needed) in the TECHO5 model directory. With the daemon stopped, select `muse` at threshold 0.85, turn off automatic follow-ups and set the audio adapter endpoint to the host's Tailscale HTTP address on port 8792 with the matching key. Preserve unrelated settings and schedules. Restart the daemon and confirm the wake word is ready in its log.
4. After verifying the new route, retire the standalone harness respawn entry and disable the previous text relay. For rollback restore only the saved voice and wake settings, re-enable the old services and restart TECHO5. Avoid restoring stale schedules.

## Validation

The included classifier was trained with synthetic speech from Piper's US English LibriTTS-R medium voice set and TECHO5's openWakeWord embedding models. At threshold 0.85 the TECHO5 Go engine fired on 47 of 50 held-out positive clips and 0 of 150 comparison clips. This small synthetic check does not measure room performance. Similar words, speaker distance and background noise can affect detection.

Run `python -m unittest test_voice` with the Linux SDK installed. Use `python3 probe.py /dev/ttyACM0` only at an idle USB root console. The retired text prototype is archived under `legacy/` for reference. Keep credentials, recordings, logs and device backups out of Git.

## Local controls

After the listening tone, try “Set a ten-minute timer called pasta,” “Wake me up tomorrow at seven AM on this Dot,” “What timers are running?”, “Cancel the pasta timer,” or “Set the Dot volume to 40 percent.”

The paired Linux gadget advertises five commands to Muse. Voice requests require a connected mini PC and Muse. Once accepted, the Dot runs its own one-time alarms and countdowns. This doesn't guarantee delivery after a power loss. The physical Home Link isn't required for these commands. Anyone able to issue voice requests or run commands under the paired account may control these features.

| Command | Behavior |
| --- | --- |
| dot.alarm | One-time alarm in America/New_York. Resolves today, tomorrow or the next occurrence locally. Rejects ambiguous or nonexistent times at daylight saving transitions. |
| dot.timer | Countdown from 1 second to 24 hours. |
| dot.list | Active RootDot-managed schedules and ringing status. Excludes disabled alarms. |
| dot.cancel | Cancel one scheduled or paused item by ID and revision. Use the physical Action button for ringing alarms. |
| dot.volume | Absolute speaker volume, rounded to a hardware step. Alarm ring volume is separate. |

The gateway in `controls/gateway.go` listens on the Dot's Tailscale IPv4 address at port 8765. It checks the paired peer address and a separate bearer key and forwards only the four supported API routes to the loopback dispatcher. The native API key stays on the Dot. The command client serializes calls and checks for matching pending schedules. If confirmation fails, check the list before retrying. Duplicate detection is best effort.

For this ARMv7 build, compile with `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build -o local/muse-controls controls/gateway.go`. Run on the Dot as a supervised service with the Dot and mini PC Tailscale IPv4 addresses as arguments. Use a private random 32-byte hex key in `/data/rootdot/muse-controls/key` (0600) and restrict the listener to Tailscale. On the mini PC put the Dot address and that key on separate lines in a temporary private `controls.conf` alongside `controls/install.sh`. Run the installer as root from that directory and remove the temporary credential afterward. It verifies access as musedot before restarting the SDK.

Run `python3 -m unittest discover -s controls` for offline validation. Regenerate command definitions with `python3 controls/define.py`.
