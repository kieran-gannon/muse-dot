# Five-turn live trial

This is an optional experiment on top of a working standalone installation. The normal build and installation leave it off. Muse receives microphone audio during listening windows, including nearby speech. As with the original service, opening a call may replace an existing phone call. No permission changes are required.

Say **Hey Muse**, wait for the tone and speak. Wait for the next listening tone after each answer. The first slot allows four follow-ups, each with a 15-second listening window. Muse's separate 15-second idle timer starts from SDK activity, so long speaker buffering can shorten the effective window. One call has a five-minute ceiling. The fifth reply closes the call. A fresh wake starts over. The hardware microphone mute and existing local alarm handling remain with TECHO5. The prototype does not support talking over replies.

## Design

The experimental Go build sends 16 kHz microphone frames to port 8793 on loopback while TECHO5 listens. Each connection begins with one byte (0 for fresh wake, 1 for follow-up) and the existing voice key. Both directions frame signed little-endian PCM with a big-endian uint32 byte count. Zero ends the input or reply. The bridge upsamples to 24 kHz and keeps a single SDK VoiceCall running between connections, feeding silence while TECHO5 plays audio. It waits for SDK working and response events to settle and 650 ms without more output before closing a reply. Test long answers and pauses before relying on this heuristic. A dropped session cannot be resumed or automatically replayed.

The regular service stays on port 8792. If the experimental listener cannot be reached at start, the existing voice path takes over. An in-flight failed request is never retried automatically. Keep the prototype isolated from the regular package directory.

## Temporary deployment for developers

On the build host after the [standard setup](../INSTALL.md), run the following in the repository with Go on PATH. Use a separate worktree for concurrent builds.

```sh
MUSE_LIVE=1 python3 wake/build-daemon.py
(cd local/ww/techo5/echod && CGO_ENABLED=0 go test -tags dot -overlay="$(realpath ../../live.json)" ./internal/feature/voice ./internal/feature/wakeword)
PYTHONPATH=standalone python3 -m unittest discover -s standalone
```

Copy standalone/live.py and standalone/dot_audio.py as root-readable, service-readable files (0644) into /data/rootdot/muse/root/opt/muse-live. Use root-owned directories (0755). Stage local/ww/echod-live as /run/muse-live/echod with mode 0755 and compare its SHA-256 with the host copy. On the Dot run the following once, only when port 8793 is unused.

```sh
cd /data/rootdot/muse
umask 077
export SSL_CERT_FILE=/etc/muse-ca.pem SSL_CERT_DIR=/etc/no-ca-dir
chroot root /usr/bin/python3 -IBu /opt/muse-live/live.py </dev/null >/run/muse-live.log 2>&1 &
echo $! >/run/muse-live.pid
```

Confirm UID 23170, loopback-only port 8793 and a clean startup log. Verify no active playback, call or imminent alarm. Compare the scheduler before and after. Hold and stop echod using the standard installation procedure. With echod stopped, bind mount the staged binary over /usr/local/bin/echod using `mount -o bind /run/muse-live/echod /usr/local/bin/echod`. Clear the hold and reload init. Wait for the native API and wake detector. Only then run `touch /run/muse-live.enabled`. Inspect /run/muse-live.log for one call opening and numbered turns. No user transcripts or PCM are written by this bridge.

To disable immediately for future turns, remove /run/muse-live.enabled. End any active call and stop only the verified live.py PID. Reboot when safe to discard the temporary mount, or stop echod under hold, unmount /usr/local/bin/echod, clear the hold and reload init. Verify the original daemon and schedules. This trial never edits the saved follow-up settings or init entries.
