import json
import unittest

from export_site import public_result


class PublicExportTests(unittest.TestCase):
    def test_api_identifiers_reasoning_and_private_metadata_are_removed(self):
        result={"metadata":{"requested_model":"model","cost_usd":0.01,"api_key":"PRIVATE_KEY",
                            "usage":{"input_tokens":20,"cost":0.01,"private":"PRIVATE_USAGE"}},
                "response":{"id":"PRIVATE_ID","user_id":"PRIVATE_USER","status":"completed",
                            "output":[{"type":"reasoning","content":"PRIVATE_REASONING"}]},
                "raw_response":"PRIVATE_ENVELOPE","raw_model_text":"Model output",
                "parsed_json":{"summary":"Model output"},"error":None,
                "postprocessing":{"operation":"Parse JSON","private":"PRIVATE_POSTPROCESSING"}}
        exported=public_result(result)
        serialized=json.dumps(exported)
        self.assertNotIn("PRIVATE_",serialized)
        self.assertEqual(exported["raw_model_text"],"Model output")
        self.assertEqual(exported["metadata"]["cost_usd"],0.01)
        self.assertEqual(exported["response"]["status"],"completed")
        self.assertEqual(exported["parsed_json"],result["parsed_json"])


if __name__=='__main__':
    unittest.main()
