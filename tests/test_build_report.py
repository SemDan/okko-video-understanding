import hashlib
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from build_report import inspect_analysis, load_experiment, render_html


class ReviewTests(unittest.TestCase):
    def test_detects_gap_unknown_character_and_bad_event_time(self):
        analysis = {"characters": [{"id": "c1"}], "scenes": [
            {"start_sec": 0, "end_sec": 20, "character_ids": ["c1"], "events": []},
            {"start_sec": 21, "end_sec": 30, "character_ids": ["missing"], "events": [
                {"start_sec": 18, "end_sec": 25, "character_ids": []}]}]}
        review = inspect_analysis(analysis, 30)
        self.assertEqual(review["scene_count"], 2)
        self.assertEqual(review["event_count"], 1)
        self.assertEqual(len(review["issues"]), 3)
        self.assertIsNone(review["semantic_accuracy"])

    def test_invalid_analysis_does_not_claim_success(self):
        for value in (None, [], {"characters": None}):
            with self.subTest(value=value):
                self.assertTrue(inspect_analysis(value, 30)["issues"])

    def test_valid_intervals_do_not_imply_semantic_accuracy(self):
        review = inspect_analysis({"characters": [], "scenes": [
            {"start_sec": 0, "end_sec": 30, "events": []}]}, 30)
        self.assertEqual(review["issues"], [])
        self.assertIsNone(review["semantic_accuracy"])

    def test_collection_preserves_separate_results_and_escapes_script_end(self):
        experiments = [{"id": "001", "title": "First", "result": {"parsed_json": {"summary": "first"}}},
                       {"id": "002", "title": "Second", "result": {"parsed_json": {"summary": "</script><script>bad()</script>"}}}]
        html = render_html(experiments)
        match = re.search(r'<script id="experiment-data" type="application/json">(.*?)</script>', html, re.DOTALL)
        self.assertNotIn("<script>", match.group(1))
        self.assertEqual(json.loads(match.group(1))["experiments"], experiments)
        self.assertIn('role="tablist"', html)

    def test_report_uses_snapshot_and_rejects_mismatched_video(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            video = folder / "clip.mp4"
            video.write_bytes(b"video transport fixture")
            prompt = b"saved prompt"
            (folder / "prompt.txt").write_bytes(prompt)
            result = {"metadata": {"video_sha256": hashlib.sha256(video.read_bytes()).hexdigest(),
                                   "prompt_sha256": hashlib.sha256(prompt).hexdigest()},
                      "parsed_json": {"characters": [], "scenes": [{"start_sec": 0, "end_sec": 30, "events": []}]}}
            result_path = folder / "result.json"
            result_path.write_text(json.dumps(result))
            with patch("build_report.subprocess.check_output", return_value='{"format":{"duration":"30"},"streams":[]}'):
                entry = load_experiment(result_path, video, "test")
                self.assertEqual(entry["original_result"], result)
                self.assertEqual(entry["prompt"], "saved prompt")
                self.assertFalse(entry["has_audio"])
                self.assertIsNone(entry["source"])
                video.write_bytes(b"different video")
                with self.assertRaisesRegex(ValueError, "Хеш видео"):
                    load_experiment(result_path, video)

    def test_retry_history_and_stock_attribution_are_kept_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            video=folder/'clip.mp4';video.write_bytes(b'fixture')
            (folder/'prompt.txt').write_bytes(b'prompt')
            metadata={'video_sha256':hashlib.sha256(b'fixture').hexdigest(),
                      'prompt_sha256':hashlib.sha256(b'prompt').hexdigest()}
            failed={'metadata':metadata,'error':'network failure','raw_response':None}
            latest={'metadata':metadata,'error':None,'parsed_json':{'characters':[],
                    'scenes':[{'start_sec':0,'end_sec':30,'events':[]}]}}
            first=folder/'result.json';first.write_text(json.dumps(failed))
            second=folder/'result-attempt-002.json';second.write_text(json.dumps(latest))
            (folder/'stock-clips-manifest.json').write_text(json.dumps({'clips':[
                {'filename':'clip.mp4','title':'Stock clip','credit':'Author'}]}))
            with patch('build_report.subprocess.check_output',return_value='{"format":{"duration":"30"},"streams":[]}'):
                entry=load_experiment(second,video,'010',[first])
            self.assertEqual(entry['original_result'],latest)
            self.assertEqual(entry['previous_attempts'],[failed])
            self.assertEqual(entry['source']['kind'],'stock')
            self.assertEqual(entry['title'],'Stock clip')


if __name__ == "__main__":
    unittest.main()
