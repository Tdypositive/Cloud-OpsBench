import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from hashlib import sha256

from semantic_comparison_ablation import ARMS, project, prepare, verify_design, paired_summary
from semantic_comparison_cohort import load, write
from performance_semantic_review import digest, review_prompt, validate_response
import test_performance_semantic_review


class SemanticAblationTest(unittest.TestCase):
    def test_projection_and_response_contract(self):
        fixture=test_performance_semantic_review.SemanticReviewTest()
        packet=fixture.packet()
        views=[project(packet,arm) for arm in ARMS]
        self.assertEqual(views[0]["sources"],[])
        self.assertEqual(views[1]["sources"],packet["sources"])
        self.assertEqual(views[2],packet)
        self.assertEqual(views[0]["signal"],views[2]["signal"])
        self.assertEqual(len({review_prompt(p).rsplit("\n",1)[0] for p in views}),1)
        self.assertIsNotNone(validate_response(views[0],fixture.answer(views[0])))
        invalid=fixture.answer(views[0])
        invalid["verdict"]="code_mechanism_indicated"
        self.assertIsNone(validate_response(views[0],invalid))
        self.assertIsNone(validate_response(views[0],fixture.answer(packet)))

    def test_frozen_matched_design(self):
        fixture=test_performance_semantic_review.SemanticReviewTest()
        packet=fixture.packet()
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            parent=root/"cohort"
            (parent/"packets").mkdir(parents=True)
            item={"case":"boutique/example/1","target":"app/"+packet["app"],
                "status":"ready_for_semantic_review","packet_id":packet["packet_id"],
                "source_count":len(packet["sources"]),
                "prompt_sha256":sha256(review_prompt(packet).encode()).hexdigest()}
            item["item_id"]=digest({"case":item["case"],"target":item["target"]})
            write(parent/"packets"/(item["item_id"]+".json"),packet)
            manifest={"schema":1,"scope":"native_observation_cohort_not_agent_trajectory","items":[item],"counts":{}}
            manifest["manifest_id"]=digest(manifest)
            write(parent/"manifest.json",manifest)
            design=prepare(parent,root/"views")
            self.assertEqual(verify_design(parent,root/"views"),design)
            target=root/"views"/ARMS[0]/"packets"/(item["item_id"]+".json")
            target.unlink()
            write(target,packet)
            with self.assertRaises(ValueError):
                verify_design(parent,root/"views")

    def test_paired_changes_and_missing_responses(self):
        item={"item_id":"a"}
        rows={ARMS[0]:[(item,"resource_pressure_more_supported")],
              ARMS[1]:[(item,"undetermined")],ARMS[2]:[(item,"missing_response")]}
        result=paired_summary(rows,lambda _:False)
        self.assertEqual(result["planned_items"],1)
        self.assertEqual(result["paired_transitions"]["signal_only_to_signal_code"],
            [{"label":"cpu_incorrect","before":"resource_pressure_more_supported","after":"undetermined","count":1}])
        self.assertEqual(result["arms"][ARMS[2]]["incorrect_cpu"]["valid_responses"],0)
        with self.assertRaises(ValueError):
            paired_summary(dict(rows,full_context=[]),lambda _:False)


if __name__=="__main__":
    unittest.main()
