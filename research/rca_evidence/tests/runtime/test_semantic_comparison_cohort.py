import tempfile
import unittest
from pathlib import Path
from hashlib import sha256

from semantic_comparison_cohort import write, load, verified_manifest, assess_responses, summarize
from performance_semantic_review import digest, review_prompt
import test_performance_semantic_review


class SemanticComparisonCohortTest(unittest.TestCase):
    def fixture(self, folder):
        folder=Path(folder)
        (folder/"packets").mkdir()
        fixture=test_performance_semantic_review.SemanticReviewTest()
        packet=fixture.packet()
        items=[]
        for case in ("boutique/example/1","boutique/example/2","boutique/example/3"):
            target="app/"+packet["app"]
            key=digest({"case":case,"target":target})
            item={"case":case,"target":target,"item_id":key,"status":"ready_for_semantic_review",
                  "packet_id":packet["packet_id"],"source_count":len(packet["sources"]),
                  "prompt_sha256":sha256(review_prompt(packet).encode()).hexdigest()}
            write(folder/"packets"/(key+".json"),packet)
            items.append(item)
        manifest={"schema":1,"scope":"test_fixture","items":items,"counts":{}}
        manifest["manifest_id"]=digest(manifest)
        write(folder/"manifest.json",manifest)
        answer=fixture.answer(packet)
        responses={"manifest_id":manifest["manifest_id"],"responses":{
            items[0]["item_id"]:answer,items[1]["item_id"]:dict(answer,packet_id="foreign")}}
        return folder,manifest,responses

    def test_missing_invalid_and_valid_are_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path,manifest,responses=self.fixture(tmp)
            rows=assess_responses(path,responses)
            self.assertEqual([v for _,v in rows],
                ["resource_pressure_more_supported","invalid_response","missing_response"])
            result=summarize(rows,lambda item:item["case"].endswith("/1"))
            self.assertEqual(result["correct_cpu"]["support_rate_valid_only"],1)
            self.assertIsNone(result["incorrect_cpu"]["support_rate_valid_only"])
            self.assertEqual(result["incorrect_cpu"]["planned"],2)
            self.assertEqual(result["incorrect_cpu"]["valid_responses"],0)

    def test_response_and_packet_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            path,manifest,responses=self.fixture(tmp)
            with self.assertRaises(ValueError):
                assess_responses(path,dict(responses,manifest_id="foreign"))
            with self.assertRaises(ValueError):
                assess_responses(path,dict(responses,responses={"foreign":{}}))
            item=manifest["items"][0]
            file=path/"packets"/(item["item_id"]+".json")
            packet=load(file)
            packet["sources"][0]["text"]="tampered"
            file.unlink()
            write(file,packet)
            with self.assertRaises(ValueError):
                verified_manifest(path)

    def test_wrong_cpu_support_is_not_native_acceptance(self):
        rows=[({"case":"a"},"resource_pressure_more_supported"),
              ({"case":"b"},"code_mechanism_indicated"),
              ({"case":"c"},"undetermined"),
              ({"case":"d"},"missing_response")]
        result=summarize(rows,lambda item:False if item["case"]!="d" else None)
        self.assertEqual(result["incorrect_cpu"]["support_rate_valid_only"],1/3)
        self.assertEqual(result["groups"]["unscored"],{"missing_response":1})
        self.assertNotIn("accuracy",result)


if __name__=="__main__":
    unittest.main()
