#!/usr/bin/env python3
"""Generate a single narration .mp3 with ElevenLabs or Atlas Cloud."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_PROVIDER = "elevenlabs"
DEFAULT_ELEVENLABS_VOICE_NAME = "Rachel"
DEFAULT_ELEVENLABS_MODEL_ID = "eleven_v3"
DEFAULT_ELEVENLABS_OUTPUT_FORMAT = "mp3_44100_128"
DEFAULT_STABILITY = 1.0  # v3 scale: 0.0 Creative, 0.5 Natural, 1.0 Robust
DEFAULT_ATLAS_MODEL_ID = "xai/tts-v1"
DEFAULT_ATLAS_VOICE_ID = "eve"
ATLAS_API_BASE = "https://api.atlascloud.ai"
ATLAS_PENDING_STATUSES = {"created", "processing"}


def _read_json(response: object) -> dict:
    payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("API returned an invalid JSON response")
    return payload


def _atlas_request_json(
    url: str,
    api_key: str,
    payload: dict | None = None,
    *,
    opener=urlopen,
) -> dict:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Authorization": f"Bearer {api_key}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=headers, method="POST" if body is not None else "GET")
    try:
        with opener(request, timeout=30) as response:
            return _read_json(response)
    except HTTPError as exc:
        raise RuntimeError(f"Atlas Cloud request failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"Atlas Cloud request failed: {exc.reason}") from exc


def _atlas_prediction(payload: dict) -> dict:
    code = payload.get("code")
    if code not in (None, 0, 200):
        raise RuntimeError(payload.get("message") or f"Atlas Cloud request failed with code {code}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("Atlas Cloud response is missing prediction data")
    return data


def generate_atlas_audio(
    *,
    text: str,
    api_key: str,
    model: str,
    voice_id: str,
    language: str,
    speed: float,
    timeout: float,
    poll_interval: float = 2.0,
    opener=urlopen,
    sleeper=time.sleep,
    monotonic=time.monotonic,
) -> bytes:
    request_payload = {
        "model": model,
        "text": text,
        "language": language,
        "voice_id": voice_id,
        "codec": "mp3",
        "sample_rate": 44100,
        "bit_rate": 128000,
        "speed": speed,
    }
    prediction = _atlas_prediction(
        _atlas_request_json(
            f"{ATLAS_API_BASE}/api/v1/model/generateAudio",
            api_key,
            request_payload,
            opener=opener,
        )
    )

    deadline = monotonic() + timeout
    while prediction.get("status") in ATLAS_PENDING_STATUSES:
        request_id = prediction.get("id")
        if not request_id:
            raise RuntimeError("Atlas Cloud response is missing the prediction ID")
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise RuntimeError(f"Atlas Cloud prediction timed out after {timeout:g}s")
        sleeper(min(poll_interval, remaining))
        prediction = _atlas_prediction(
            _atlas_request_json(
                f"{ATLAS_API_BASE}/api/v1/model/prediction/{request_id}",
                api_key,
                opener=opener,
            )
        )

    if prediction.get("status") != "completed":
        detail = prediction.get("error") or prediction.get("status") or "unknown status"
        raise RuntimeError(f"Atlas Cloud prediction failed: {detail}")
    outputs = prediction.get("outputs")
    if not isinstance(outputs, list) or not outputs or not isinstance(outputs[0], str):
        raise RuntimeError("Atlas Cloud prediction completed without an audio URL")

    audio_url = outputs[0]
    if not audio_url.startswith("https://"):
        raise RuntimeError("Atlas Cloud returned a non-HTTPS audio URL")
    try:
        with opener(Request(audio_url, method="GET"), timeout=30) as response:
            audio = response.read()
    except HTTPError as exc:
        raise RuntimeError(f"Audio download failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"Audio download failed: {exc.reason}") from exc
    if not audio:
        raise RuntimeError("Atlas Cloud returned an empty audio file")
    return audio


def _write_audio(out: Path, audio: bytes) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_name(f".{out.name}.part")
    try:
        temporary.write_bytes(audio)
        temporary.replace(out)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a narration .mp3.")
    parser.add_argument("--provider", choices=("elevenlabs", "atlas"), default=DEFAULT_PROVIDER)
    parser.add_argument("--out", required=True, help="Output .mp3 path (overwrites if exists)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text", help="Narration text")
    group.add_argument("--text-file", help="Path to a text file with narration")
    parser.add_argument("--voice-name", default=DEFAULT_ELEVENLABS_VOICE_NAME, help="ElevenLabs voice name to search for")
    parser.add_argument("--voice-id", help=f"Exact provider voice ID (Atlas default: {DEFAULT_ATLAS_VOICE_ID})")
    parser.add_argument("--model", help="Provider model ID (defaults to eleven_v3 or xai/tts-v1)")
    parser.add_argument("--stability", type=float, default=DEFAULT_STABILITY, help=f"ElevenLabs voice stability 0.0-1.0 (default: {DEFAULT_STABILITY})")
    parser.add_argument("--similarity-boost", type=float, default=0.75, help="ElevenLabs similarity boost")
    parser.add_argument("--style", type=float, default=0.0, help="ElevenLabs style exaggeration")
    parser.add_argument("--format", default=DEFAULT_ELEVENLABS_OUTPUT_FORMAT, help=f"ElevenLabs output format (default: {DEFAULT_ELEVENLABS_OUTPUT_FORMAT})")
    parser.add_argument("--language", default="auto", help="Atlas Cloud language code (default: auto)")
    parser.add_argument("--speed", type=float, default=1.0, help="Atlas Cloud speech speed, 0.7-1.5 (default: 1.0)")
    parser.add_argument("--atlas-timeout", type=float, default=120, help="Maximum Atlas Cloud polling time in seconds (default: 120)")
    args = parser.parse_args()

    text = args.text
    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8").strip()
    if not text:
        print("Narration text is empty", file=sys.stderr)
        return 1

    out = Path(args.out)
    try:
        if args.provider == "atlas":
            api_key = os.environ.get("ATLASCLOUD_API_KEY")
            if not api_key:
                print("ATLASCLOUD_API_KEY is required for the Atlas provider (see .env.example)", file=sys.stderr)
                return 1
            if not 0.7 <= args.speed <= 1.5:
                print("--speed must be between 0.7 and 1.5 for the Atlas provider", file=sys.stderr)
                return 1
            if args.atlas_timeout <= 0:
                print("--atlas-timeout must be greater than zero", file=sys.stderr)
                return 1
            audio = generate_atlas_audio(
                text=text,
                api_key=api_key,
                model=args.model or DEFAULT_ATLAS_MODEL_ID,
                voice_id=args.voice_id or DEFAULT_ATLAS_VOICE_ID,
                language=args.language,
                speed=args.speed,
                timeout=args.atlas_timeout,
            )
            _write_audio(out, audio)
        else:
            api_key = os.environ.get("ELEVENLABS_API_KEY")
            if not api_key:
                print("ELEVENLABS_API_KEY is required (see .env.example)", file=sys.stderr)
                return 1
            try:
                from elevenlabs import VoiceSettings
                from elevenlabs.client import ElevenLabs
            except ImportError:
                print("The elevenlabs package is required for the ElevenLabs provider", file=sys.stderr)
                return 1

            client = ElevenLabs(api_key=api_key)
            voice_id = args.voice_id
            if not voice_id:
                voices = client.voices.search(search=args.voice_name)
                match = next((v for v in voices.voices if v.name == args.voice_name), None)
                if not match:
                    print(
                        f"Voice not found: '{args.voice_name}'. Add it to your ElevenLabs "
                        "account's Voice Library first, or pass --voice-id directly.",
                        file=sys.stderr,
                    )
                    return 1
                voice_id = match.voice_id

            voice_settings = VoiceSettings(
                stability=args.stability,
                similarity_boost=args.similarity_boost,
                style=args.style,
                use_speaker_boost=True,
            )
            audio = client.text_to_speech.convert(
                text=text,
                voice_id=voice_id,
                model_id=args.model or DEFAULT_ELEVENLABS_MODEL_ID,
                voice_settings=voice_settings,
                output_format=args.format,
            )
            _write_audio(out, b"".join(audio))
    except (OSError, RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
