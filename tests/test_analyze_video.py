import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import analyze_video as app


class Response(io.BytesIO):
    status = 200


def envelope(text='{"summary": "Тест"}', **extra):
    return json.dumps({
        "model": "returned-model", "provider": "Google AI Studio",
        "status": "completed", "usage": {"cost": 0, "input_tokens": 100},
        "output": [{"type": "message", "role": "assistant", "content": [
            {"type": "output_text", "text": text}]}], **extra,
    })


class RequestTests(unittest.TestCase):
    def request(self, raw):
        with patch.object(app, "urlopen", return_value=Response(raw.encode())):
            return app.run_request({"model": "test"}, "fake-key", 5, {})

    def test_success_and_zero_cost(self):
        raw = envelope()
        result = self.request(raw)
        self.assertEqual(result["raw_response"], raw)
        self.assertEqual(result["parsed_json"], {"summary": "Тест"})
        self.assertEqual(result["metadata"]["cost_usd"], 0)
        self.assertGreaterEqual(result["metadata"]["elapsed_seconds"], 0)
        self.assertIsNone(result["error"])

    def test_invalid_model_json_keeps_text_usage_and_response(self):
        raw = envelope("invalid JSON")
        result = self.request(raw)
        self.assertEqual(result["raw_response"], raw)
        self.assertEqual(result["raw_model_text"], "invalid JSON")
        self.assertEqual(result["metadata"]["usage"]["input_tokens"], 100)
        self.assertIsNone(result["parsed_json"])
        self.assertTrue(result["error"])

    def test_exact_markdown_fence_is_parsed_without_changing_original(self):
        text = '```json\n{"summary": "Тест"}\n```'
        raw = envelope(text)
        result = self.request(raw)
        self.assertIsNone(result["error"])
        self.assertEqual(result["json_parse_mode"], "markdown_fence")
        self.assertEqual(result["raw_response"], raw)
        self.assertEqual(result["raw_model_text"], text)
        self.assertEqual(result["parsed_json"], {"summary": "Тест"})

    def test_fence_does_not_hide_prose_or_repair_json(self):
        for text in ('Prose\n```json\n{}\n```', '```json\n{bad}\n```'):
            with self.subTest(text=text):
                result = self.request(envelope(text))
                self.assertTrue(result["error"])
                self.assertIsNone(result["parsed_json"])

    def test_bad_envelope_and_missing_metadata(self):
        for raw in ("not JSON", "[]", '{"status":"completed"}', '{"output":null}'):
            with self.subTest(raw=raw):
                result = self.request(raw)
                self.assertEqual(result["raw_response"], raw)
                self.assertTrue(result["error"])

    def test_incomplete_response_is_error(self):
        result = self.request(envelope(status="incomplete"))
        self.assertTrue(result["error"])
        self.assertIsNotNone(result["raw_response"])

    def test_http_and_network_errors(self):
        for body in (b'{"error":{"message":"rate limit"}}', b"Bad gateway"):
            error = HTTPError(app.API_URL, 429, "Error", {}, io.BytesIO(body))
            with patch.object(app, "urlopen", side_effect=error):
                result = app.run_request({}, "fake-key", 5, {})
            self.assertEqual(result["http_status"], 429)
            self.assertEqual(result["raw_response"], body.decode())
            self.assertTrue(result["error"])
        with patch.object(app, "urlopen", side_effect=URLError("offline")):
            result = app.run_request({}, "fake-key", 5, {})
        self.assertIsNone(result["raw_response"])
        self.assertTrue(result["error"])

    def test_cli_payload_persistence_dry_run_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "test.mp4"
            video.write_bytes(b"synthetic transport fixture, not a playable video")
            output = Path(directory) / "result.json"
            args = [str(video), "--model", "test/model", "--provider", "google-ai-studio",
                    "--output", str(output)]
            with patch.dict("os.environ", {"OPENROUTER_API_KEY": "fake-key"}), \
                 patch.object(app, "urlopen", return_value=Response(envelope().encode())) as send, \
                 patch("sys.stdout", new_callable=io.StringIO), \
                 patch("sys.stderr", new_callable=io.StringIO):
                self.assertEqual(app.main(args + ["--dry-run"]), 0)
                send.assert_not_called()
                self.assertFalse(output.exists())
                self.assertEqual(app.main(args), 0)
                payload = json.loads(send.call_args.args[0].data)
                content = payload["input"][0]["content"]
                self.assertEqual(content[0]["text"], (app.ROOT / "prompts/video_analysis.txt").read_text())
                self.assertTrue(content[1]["video_url"].startswith("data:video/mp4;base64,"))
                self.assertEqual(payload["provider"], {"only": ["google-ai-studio"], "allow_fallbacks": False})
                saved = json.loads(output.read_text())
                self.assertEqual(saved["parsed_json"]["summary"], "Тест")
                self.assertEqual(len(saved["metadata"]["prompt_sha256"]), 64)
                send.reset_mock()
                self.assertEqual(app.main(args), 1)
                send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
