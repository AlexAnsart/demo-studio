---
name: narrate
description: Generates a narration voiceover .mp3 for a demo video script using ElevenLabs or Atlas Cloud — configurable provider, voice, and model with a deterministic output filename. Use when the user asks to add a voiceover, narration, or spoken audio to a demo/tutorial video.
---

# Narrate — generate a voiceover

Turns a plain-text script into an `.mp3` narration track. This is stage 1 of the
full pipeline (`produce-video`); use it standalone if you already have a silent
video and just need the voice.

Choose `elevenlabs` (the default) or `atlas` as the provider. The selected
provider requires `ELEVENLABS_API_KEY` or `ATLASCLOUD_API_KEY`, respectively
(see `.env.example` at the project root). No key, no narration —
`produce-video` and `film-demo` both work fine without this skill (silent video
only).

## Quick start

```bash
pip install -r scripts/requirements.txt   # once, for the ElevenLabs provider

python scripts/generate_narration.py \
  --out demos/<slug>/narration.mp3 \
  --text "Here's how it works. Type your task, hit add, and watch it appear instantly."
```

Or `--text-file script.txt` for longer scripts. The script writes exactly one
`.mp3` at `--out` — no auto-naming, so it composes cleanly into a pipeline.

For Atlas Cloud, select the provider explicitly:

```bash
python scripts/generate_narration.py \
  --provider atlas \
  --out demos/<slug>/narration.mp3 \
  --text-file script.txt
```

Atlas uses `xai/tts-v1`, voice `eve`, and automatic language detection by
default. Override these with `--model`, `--voice-id`, and `--language`. The
generation request is submitted once; only prediction status is polled, with
the bounded `--atlas-timeout` (120 seconds by default).

## Defaults (override via flags or `demo.config.json` → `narration`)

| Setting | ElevenLabs | Atlas Cloud | Flag |
|---------|------------|-------------|------|
| Voice | `Rachel` (searched by name) | `eve` (voice ID) | `--voice-name` / `--voice-id` |
| Model | `eleven_v3` | `xai/tts-v1` | `--model` |
| Stability | `1.0` | — | `--stability` |
| Language | — | `auto` | `--language` |
| Speed | — | `1.0` | `--speed` |
| Output | `mp3_44100_128` | MP3, 44.1 kHz, 128 kbps | `--format` (ElevenLabs only) |

Pick a voice from your own ElevenLabs account (or a shared voice you've added
to your library) and set it once in `demo.config.json` → `narration.voiceName`
so every video in the project uses the same voice. `--voice-name` does a
`voices.search()` by exact name — if you get "voice not found", the voice
either isn't in your account yet (add it from the ElevenLabs Voice Library
first) or the name doesn't match exactly; pass `--voice-id` instead to skip
the search entirely.

## Script-writing rules (these make sync easier later)

- **Plain sentences, one idea each.** `sync-narration` aligns and cuts at
  sentence boundaries — a 40-word sentence covering three on-screen actions
  cannot be split apart later.
- **Write to match the pacing you'll film**, not the other way around. ~150
  words/minute is natural TTS speed — a 60-90s video needs roughly 150-220
  words of narration.
- **No stage directions or brackets** ("[pause]", "(click here)") — the model
  reads them aloud. Convey pacing with actual punctuation and sentence breaks.
- **Say what's on screen in the order it happens.** `sync-narration` maps
  sentence order to beat order 1:1 — reordering later means re-aligning.

## Gate before moving on

```bash
ffprobe -v error -show_entries format=duration -of csv=p=0 demos/<slug>/narration.mp3
```

Confirm the duration is plausible for the word count (~150 wpm). Regenerating
costs API credits — only do it when the script text actually changes; reuse
the existing `.mp3` otherwise.

## Deliverable

Report the output path, duration, provider, voice/model used, and word count.
If the selected provider's API key is missing, say so explicitly and stop — do
not silently fall back to a different provider or skip narration without
telling the user.
