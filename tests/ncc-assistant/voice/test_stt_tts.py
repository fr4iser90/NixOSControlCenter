"""Unit tests for the gateway STT/TTS clients — request builders and parsers.

No network: only the pure builders/parsers are exercised (urlopen stays
untouched).
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "nixos/modules/specialized/ncc-assistant"
)
sys.path.insert(0, str(MODULE_ROOT))

from voice import stt, tts  # noqa: E402
from voice.config import VoiceConfig  # noqa: E402

CFG = VoiceConfig.from_env(
    {
        "NCC_VOICE_ENDPOINT": "https://ai.example.com",
        "NCC_VOICE_API_KEY": "gw_test",
        "NCC_VOICE_LANGUAGE": "de",
        "NCC_VOICE_TTS_VOICE": "de_DE-kerstin-low",
    }
)


class SttTests(unittest.TestCase):
    def test_multipart_shape(self):
        body = stt.build_multipart(
            "BOUND", {"model": "stt", "language": "de"}, "voice.wav", b"RIFFDATA"
        )
        self.assertIn(b"--BOUND\r\n", body)
        self.assertIn(b'name="model"', body)
        self.assertIn(b"stt", body)
        self.assertIn(b'name="language"', body)
        self.assertIn(b'filename="voice.wav"', body)
        self.assertIn(b"RIFFDATA", body)
        self.assertTrue(body.endswith(b"\r\n--BOUND--\r\n"))

    def test_parse_json_text(self):
        self.assertEqual(
            stt.parse_transcript_response("application/json", b'{"text": "hallo welt"}'),
            "hallo welt",
        )

    def test_parse_json_transcript_key(self):
        self.assertEqual(
            stt.parse_transcript_response("application/json", b'{"transcript": "hi"}'),
            "hi",
        )

    def test_parse_plain_text(self):
        self.assertEqual(stt.parse_transcript_response("text/plain", b"hallo"), "hallo")

    def test_parse_empty_rejected(self):
        with self.assertRaises(stt.SttError):
            stt.parse_transcript_response("application/json", b"")

    def test_parse_json_without_text_rejected(self):
        with self.assertRaises(stt.SttError):
            stt.parse_transcript_response("application/json", b'{"error": "x"}')

    def test_parse_broken_json_rejected(self):
        with self.assertRaises(stt.SttError):
            stt.parse_transcript_response("application/json", b"{broken")

    def test_build_request(self):
        request = stt.build_request(CFG, b"WAV", boundary="FIXED")
        self.assertEqual(request.full_url, "https://ai.example.com/v1/audio/transcriptions")
        self.assertEqual(request.get_method(), "POST")
        self.assertIn("multipart/form-data; boundary=FIXED", request.headers["Content-type"])
        self.assertEqual(request.headers["Authorization"], "Bearer gw_test")
        body = request.data
        self.assertIn(b'name="model"', body)
        self.assertIn(b"stt", body)
        self.assertIn(b"name=\"language\"", body)
        self.assertIn(b"de", body)


class TtsTests(unittest.TestCase):
    def test_payload_defaults(self):
        payload = tts.build_payload(CFG, "hallo")
        self.assertEqual(payload, {"model": "tts", "input": "hallo", "voice": "de_DE-kerstin-low"})

    def test_payload_with_format(self):
        cfg = VoiceConfig.from_env({"NCC_VOICE_TTS_RESPONSE_FORMAT": "wav"})
        payload = tts.build_payload(cfg, "hallo")
        self.assertEqual(payload["response_format"], "wav")

    def test_build_request(self):
        request = tts.build_request(CFG, "hallo")
        self.assertEqual(request.full_url, "https://ai.example.com/v1/audio/speech")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.headers["Content-type"], "application/json")
        self.assertEqual(request.headers["Accept"], "audio/wav")
        self.assertEqual(request.headers["Authorization"], "Bearer gw_test")
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["input"], "hallo")
        self.assertEqual(body["voice"], "de_DE-kerstin-low")


if __name__ == "__main__":
    unittest.main()