"""Build from the pinned upstream TECHO5 revision."""
import json
import subprocess
from pathlib import Path
import os
import shutil

here = Path(__file__).resolve().parent
out = here.parent / 'local/ww'
out.mkdir(parents=True, exist_ok=True)
SOURCE = out / "techo5"
PIN = "7fb1631b3c5760fb09edf8d9526edd33a784d856"
PATCH = here.parent / "native/techo5.patch"
OVERLAY = here.parent / "native/overlay"
GO = shutil.which("go")
if not GO:
    raise SystemExit("Add Go 1.27.3 to PATH")

def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def prepare():
    if not SOURCE.exists():
        SOURCE.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--filter=blob:none", "--no-checkout",
             "https://github.com/HuskerMinion/techo5.git", SOURCE])
        run(["git", "-C", SOURCE, "sparse-checkout", "set", "echod"])
        run(["git", "-C", SOURCE, "checkout", PIN])
    actual = subprocess.check_output(["git", "-C", SOURCE, "rev-parse", "HEAD"], text=True).strip()
    if actual != PIN:
        raise RuntimeError("Checkout is not the pinned revision; refusing to change it")
    differences = subprocess.check_output([
        "git", "-C", SOURCE, "diff", "--binary", "--src-prefix=a/", "--dst-prefix=b/"])
    expected = PATCH.read_bytes()
    if differences != expected:
        if differences:
            raise RuntimeError("Checkout has unexpected changes; refusing to overwrite them")
        run(["git", "-C", SOURCE, "apply", "--check", PATCH])
        run(["git", "-C", SOURCE, "apply", PATCH])
    for item in OVERLAY.rglob("*"):
        if not item.is_file():
            continue
        destination = SOURCE / item.relative_to(OVERLAY)
        if destination.exists() and destination.read_bytes() != item.read_bytes():
            raise RuntimeError(f"Overlay differs at {destination}; refusing to overwrite")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            shutil.copyfile(item, destination)


prepare()
src = SOURCE / 'echod'
detect = src / 'internal/feature/detect'
files = {str(detect / 'muse.go'): str(here / 'muse.go')}

def patch(path, anchor, replacement):
    text = path.read_text()
    if text.count(anchor) != 1:
        raise ValueError(f'Unexpected source in {path}')
    target = out / path.name
    target.write_text(text.replace(anchor, replacement))
    files[str(path)] = str(target)

anchor = 'if k == wake.KindOpenWakeWord {'
patch(detect / 'backends.go', anchor, 'if k == "muse" { return &museBackend{}, nil }\n\t' + anchor)
patch(src / 'internal/lib/wake/models.go', 'return out, nil\n}', '''if info, err := os.Stat(MuseRunner); err == nil && info.Mode().IsRegular() && info.Mode().Perm()&1 != 0 {
        for _, m := range out {
            if m.ID == "hey_muse" { return out, nil }
        }
        out = append(out, Model{ID:"hey_muse", Phrase:"Hey Muse", Languages:[]string{"en"}, Kind:"muse"})
    }
    return out, nil
}

const MuseRunner = "/usr/local/bin/hey-muse"''')
live = os.environ.get("MUSE_LIVE") == "1" or os.environ.get("MUSE_DUPLEX") == "1"
if live:
    feature = src / "internal/feature"
    voice = feature / "voice"
    wake = feature / "wakeword"
    for folder, name in ((voice, "live.go"), (voice, "live_test.go"), (wake, "live_settings.go")):
        files[str(folder / name)] = str(here.parent / "standalone" / name)

    def transform(path, edits):
        text = path.read_text()
        for anchor, replacement in edits:
            if text.count(anchor) != 1:
                raise ValueError(f"Unexpected {anchor} in {path}")
            text = text.replace(anchor, replacement)
        target = out / path.name
        target.write_text(text)
        files[str(path)] = str(target)

    transform(voice / "direct.go", [
        ("type direct struct {", "type direct struct {\n live *liveTurn"),
        ("d.pcm = append(d.pcm, frame...)", """
        if d.live != nil {
            if len(frame)>0 { d.live.send(frame) }
            return nil
        }
        d.pcm = append(d.pcm, frame...)"""),
        ("ctx := d.ctx\n\tpcm :=", """ctx := d.ctx
        if ctx != nil && d.live != nil {
            t := d.live
            d.live = nil
            d.mu.Unlock()
            d.finishLive(ctx,t)
            return nil
        }
        pcm :="""),
        ("d.ctx, d.cancel = nil, nil", "d.live = nil\n d.ctx, d.cancel = nil, nil"),
    ])
    patch(voice / "hermes.go", "d.pcm = d.pcm[:0]",
          "d.live = startLive(d.ctx, followUp)\n d.pcm = d.pcm[:0]")
    transform(wake / "settings.go", [
        ("return time.Duration(saved(slot).FollowUp)", """if slot == 0 && MuseLive() { return 15*time.Second }
        return time.Duration(saved(slot).FollowUp)"""),
        ("return saved(slot).FollowUps", """if slot == 0 && MuseLive() { return 4 }
        return saved(slot).FollowUps"""),
    ])
duplex = os.environ.get("MUSE_DUPLEX") == "1"
if duplex:
    mic = src / "internal/hardware/mic"
    for folder, name in ((mic, "mic"), (voice, "voice")):
        for suffix in (".go", "_test.go"):
            source = here.parent / "duplex" / (name + suffix)
            if source.exists():
                files[str(folder / ("muse_duplex" + suffix))] = str(source)
    speaker = src / "internal/hardware/speaker"
    transform(speaker / "speaker.go", [
        ("type Player struct {", """// MuseSpeech scopes the optional Dot curve to the live speaker claim.
func (p *Player) MuseSpeech(active bool) { p.museSpeech.Store(active) }

type Player struct {
    museSpeech atomic.Bool"""),
        ("p.overlay = max(0, p.overlay-take)", """hasOverlay := p.overlay > 0
        p.overlay = max(0, p.overlay-take)"""),
        ("curve := p.inFront()", """curve := p.inFront()
        if tuned && out == OutputSpeaker && p.museSpeech.Load() && p.lifted != nil &&
            take > 0 && !hasOverlay && !ringing && bedTake == 0 && underTake == 0 && len(rendered) == 0 {
            curve = p.lifted
        }"""),
    ])
    transform(mic / "mic.go", [
        ("type Source struct {", "type Source struct {\n duplex *duplexTap"),
        ("if canceled := s.cancel.apply(raw, cancelInput(s.mixer, mics, frame)); canceled != nil {",
         """input := cancelInput(s.mixer, mics, frame)
            if s.duplex != nil && s.duplex.far>32 {
                // Freeze before a loud near-end onset can corrupt the echo estimate.
                var ref [FrameSamples]int16
                referenceInto(raw,ref[:])
                if duplexPower(input)>max(144,duplexPower(ref[:])*.12) {s.cancel.filter.SetAdapting(false)}
            }
            if canceled := s.cancel.apply(raw, input); canceled != nil {
                if s.duplex != nil {
                    learn := s.duplex.observe(input, canceled, s.cancel.ref)
                    s.cancel.filter.SetAdapting(learn)
                }"""),
        ("s.remember(frame)", """if s.duplex != nil {
            if !s.Canceling() { s.duplex.suppress=false; s.cancel.filter.SetAdapting(true) }
            s.duplexFrame(frame,cut)
        }
        s.remember(frame)"""),
    ])
    transform(voice / "conversation.go", [
        ("evCancel                       //", "evDuplexDone\n evCancel                       //"),
        ("type conversation struct {", """type conversation struct {
            duplexCancel context.CancelFunc
            duplexSerial uint64"""),
        ("case evScored:", """case evDuplexDone:
            if c.duplexCancel != nil && e.reply == c.duplexSerial {
                c.idle("duplex ended", activity.Answered)
            }
        case evScored:"""),
        ("recording.Get().Opens(c.turn.ID(), slot)", """if c.tryDuplex(n) { return true }
        recording.Get().Opens(c.turn.ID(), slot)"""),
        ("was := c.phase\n\tc.stopStreaming()", """was := c.phase
        if c.duplexCancel != nil {
            c.duplexCancel()
            c.duplexCancel = nil
        }
        c.stopStreaming()"""),
    ])
overlay = out / ('duplex.json' if duplex else 'live.json' if live else 'overlay.json')
overlay.write_text(json.dumps({'Replace': files}))
package = 'github.com/HuskerMinion/techo5/echod/internal/layout'
flags = f'-s -w -buildid= -X {package}.Version=1.0.61-rootdot -X {package}.GitCommit=7fb1631-rootdot-muse'
subprocess.run([str(GO), 'build', '-overlay', str(overlay), '-p=2', '-mod=readonly',
                '-tags', 'dot', '-trimpath', '-buildvcs=false', '-ldflags', flags,
                '-o', str(out / ('echod-duplex' if duplex else 'echod-live' if live else 'echod')), './cmd/echod'], cwd=src, check=True,
               env=os.environ | dict(GOWORK="off", GOTOOLCHAIN="local", CGO_ENABLED='0', GOOS='linux', GOARCH='arm', GOARM='7'))
