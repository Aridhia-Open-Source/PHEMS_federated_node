# Demo deck

A screenshot deck of the demo, recorded from a local Flux deploy. The wiki page "Flux With Local Gitea"
("Record the demo for a presentation") explains how to record it.

- `deck.pptx` - the latest deck. Its title slide gives the chart version and the date it was recorded.
- `shots/` - the screenshots in the deck.
- `template.pptx` - the base the deck is built on.
- `onboarding-story.yaml` - the story the slides follow.

Record it again: `mise run demo-setup`, then `mise run demo-deck` (`--from-shots` rebuilds the deck from
`shots/` without taking new screenshots; `mise run demo-shots` takes screenshots only).

## Open the deck from WSL

Add this to `~/.bash_aliases`, then `source ~/.bash_aliases`:

```bash
powerpoint() { [ -f "$1" ] || { echo "no such file: $1"; return 1; }; powershell.exe -NoProfile -Command "Start-Process -FilePath '$(wslpath -w "$(realpath "$1")")'"; }
```

Then `powerpoint docs/demo/deck.pptx` opens it in PowerPoint (or any file in its Windows default app).
