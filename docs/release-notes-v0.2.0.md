# Muse Dot v0.2.0

**Continuous calls now use half-duplex by default.** Say “Hey Muse” once, wait for the tone, and ask your question. Pause for about half a second after Muse finishes before asking a follow-up. Say “goodbye” between replies or press Action to end the call.

The SDK discards microphone input during audible playback and a short settling period. This reduces the chance that Muse responds to its own voice. Speech during replies is discarded, so you’ll need to repeat anything said too early. The light ring stays lit throughout the call, and nearby voices can still prompt a reply while Muse is listening.

The updated audio daemon also compares possible interruptions with recent speaker playback. [Experimental full-duplex](configuration.md#conversation-mode) remains available for people who want to interrupt by voice. The setting takes effect on the next call.

## Installation and upgrade

- **New installations** can follow the [installation guide](installation.md).
- **Existing v0.1.1 installations with continuous calls** can use the [upgrade guide](upgrading.md#upgrading-to-v020). Rebuild the daemon for the playback comparison feature. A runtime-only upgrade enables half-duplex while retaining the existing audio daemon.
- Review [recovery options](rollback.md) before upgrading. Keep your pairing files and credentials in place.

## Verification

The default mode was tested in conversation on one Echo Dot 2. The installed build passed a controlled reboot, service checks and backup verification. A fresh installation on a second device remains untested. See [known issues](known-issues.md) for current limitations.
