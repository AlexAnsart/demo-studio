import importlib.util
import io
import json
import unittest
from pathlib import Path


SCRIPT_PATH = Path(__file__).with_name("generate_narration.py")
SPEC = importlib.util.spec_from_file_location("generate_narration", SCRIPT_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


class AtlasGenerationTests(unittest.TestCase):
    def test_posts_once_then_polls_until_audio_is_ready(self):
        calls = []
        responses = [
            {"code": 200, "data": {"id": "request-1", "status": "created", "outputs": None}},
            {"code": 200, "data": {"id": "request-1", "status": "processing", "outputs": None}},
            {
                "code": 200,
                "data": {
                    "id": "request-1",
                    "status": "completed",
                    "outputs": ["https://static.atlascloud.ai/audio.mp3"],
                },
            },
        ]

        def opener(request, timeout):
            calls.append((request.get_method(), request.full_url, request.data, timeout))
            if request.full_url.endswith("audio.mp3"):
                return FakeResponse(b"ID3 audio")
            return FakeResponse(json.dumps(responses.pop(0)).encode("utf-8"))

        audio = MODULE.generate_atlas_audio(
            text="A short demo.",
            api_key="test-key",
            model="xai/tts-v1",
            voice_id="eve",
            language="auto",
            speed=1.0,
            timeout=10,
            poll_interval=0,
            opener=opener,
            sleeper=lambda _seconds: None,
            monotonic=lambda: 0,
        )

        self.assertEqual(audio, b"ID3 audio")
        self.assertEqual([method for method, *_rest in calls], ["POST", "GET", "GET", "GET"])
        self.assertEqual(sum(method == "POST" for method, *_rest in calls), 1)
        submitted = json.loads(calls[0][2].decode("utf-8"))
        self.assertEqual(submitted["model"], "xai/tts-v1")
        self.assertEqual(submitted["codec"], "mp3")
        self.assertEqual(submitted["sample_rate"], 44100)

    def test_failed_prediction_does_not_download(self):
        calls = []

        def opener(request, timeout):
            calls.append((request.get_method(), request.full_url, timeout))
            payload = {"code": 200, "data": {"id": "request-2", "status": "failed", "error": "bad input"}}
            return FakeResponse(json.dumps(payload).encode("utf-8"))

        with self.assertRaisesRegex(RuntimeError, "bad input"):
            MODULE.generate_atlas_audio(
                text="A short demo.",
                api_key="test-key",
                model="xai/tts-v1",
                voice_id="eve",
                language="auto",
                speed=1.0,
                timeout=10,
                opener=opener,
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "POST")


if __name__ == "__main__":
    unittest.main()
