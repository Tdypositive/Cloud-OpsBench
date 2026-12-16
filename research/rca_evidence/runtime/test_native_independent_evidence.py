"""Provider- and label-free tests of native evidence review provenance."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cdea_online_state import MARKER, POLICY
from native_main_experiment import FLAGS, arm_record, digest
from native_independent_evidence import ARMS, R1_ARMS, CONDITIONS, export, assess, write, read


class NativeIndependentEvidenceTests(unittest.TestCase):
    case="boutique/example/1"
    second="boutique/example/2"
    model="offline-model"
    settings={"tools":8,"models":8,"diagnostic_tokens":32,"review_tokens":64}
    lead={"fault_object":"app/example","root_cause":"example_mechanism"}
    raw="observed tool evidence"

    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.dest=self.root/"review"

    def plan(self,arms,cases=None,*,stateful=False):
        keys=cases or [self.case]
        raw={"schema":1,"purpose":"native_main_development_only_not_confirmatory",
             "code_revision":"a"*40,"protocol_sha256":"1"*64,"cohort_sha256":"2"*64,
             "native_source_fingerprint":{"native":"3"*64},"research_source_fingerprint":{"runtime":"4"*64},
             "automatic_retries":0,"seed":20261208,"provider_timeout_seconds":180,
             "arms":list(arms),"arm_flags":{a:dict(cdea=FLAGS[a][0],asrs=FLAGS[a][1]) for a in arms},
             "settings":self.settings,"model":self.model,"temperature":0.0,"qwen":False,
             "assignments":[{"case":c,"arms":list(reversed(arms)),"files":{"tool_cache.json":"3"*64}}
                            for c in keys]}
        if stateful:
            raw["stateful_cdea"]=True
        plan=dict(raw,plan_id=digest(raw))
        write(self.root/"plan.json",plan)
        return plan

    def archive(self,plan,case,arm,*,status="accept",draft=False):
        path=self.root/case/arm
        path.mkdir(parents=True)
        cdea,asrs=FLAGS[arm]
        active=bool(cdea and plan.get("stateful_cdea"))
        accepted=status=="accept"
        raw=self.raw
        facts=[dict(step=1,tool="Read",arguments={},status="observed",error=None,
                    observation=raw,observation_sha256=sha256(raw.encode()).hexdigest())]
        if cdea:
            value="independent automatic observation"
            facts.append(dict(facts[0],step=-1,tool="ExtraRead",observation=value,
                              observation_sha256=sha256(value.encode()).hexdigest()))
        block=MARKER+"{}" if active else ""
        prompt="PRIVATE PROMPT"+block
        if cdea:
            prompt+="\n\n## Recorded CDEA automatic observations\n"+json.dumps([
                {"ref":r["step"],"tool":r["tool"],"arguments":r["arguments"],"observation":r["observation"]}
                for r in facts if r["step"]<0])
        steps=[{"step_id":1,"action_type":"tool","action_name":"Read","action_input":{},
                "observation":raw,"error":None,"prompt":"PRIVATE PROMPT"},
               {"step_id":2,"action_type":"submit" if accepted else "internal",
                "action_name":"Submit" if accepted else "SelectSymptom","prompt":prompt}]
        name=case.split("/")[-1]
        trace={"case_id":name,"question":"reported symptom","metadata":{"model_name":self.model},
               "max_steps":self.settings["models"],"steps":steps,
               "stop_reason":"submit" if accepted else status,
               "final_answer":json.dumps({"top_3_predictions":[self.lead]}) if accepted else None}
        identity={"cdea":cdea,"asrs":asrs}
        result=dict(identity,case=case,status=status,predictions=[self.lead] if accepted else [],
                    settings={k:v for k,v in self.settings.items() if arm!="native_baseline" or k!="review_tokens"},
                    models=self.settings["models"],model_calls=2,tools=len(facts))
        execution=dict(identity,arm=arm,plan_id=plan["plan_id"],fixture=False,elapsed_seconds=0)
        if arm=="native_baseline":
            system,category,_=case.split("/")
            original=path/"native"/system/self.model/category/name/(name+".json")
            result["native_entry"]="agents/cloudops_skill_agent/run.py:run_case"
        else:
            original=path/"native"/(name+".json")
            result["native_entry"]="agents/cloudops_skill_agent/harness/harness.py:CloudOpsHarness.run_case"
            ledger=[dict({k:v for k,v in r.items() if k not in {"observation","arguments"}},args=r["arguments"])
                    for r in facts]
            write(path/"observations.json",facts)
            write(path/"ledger.json",ledger)
            write(path/"advice.json",[])
            write(path/"reviews.json",[{"draft":{"top_3_predictions":[self.lead]},"decision":"abstain"}] if draft else [])
        if active:
            execution["cdea_policy_version"]=result["cdea_policy_version"]=POLICY
            frames=[dict(prefix=n,mode="ordinary",projection=p,options=None,conditional=False)
                    for n,p in ((0,""),(len(facts),block))]
            result["online_evidence"]={"policy":POLICY,"frames":frames,
                 "state":{"E":[r["step"] for r in facts],
                          "A":[dict(ref=r["step"],tool=r["tool"],status=r["status"],
                                    sha256=r["observation_sha256"]) for r in facts]}}
        original.parent.mkdir(parents=True)
        write(original,trace)
        write(path/"trace.json",trace)
        write(path/"execution.json",execution)
        write(path/"result.json",result)
        (path/"model.jsonl").write_text("".join(json.dumps(
            dict(round=i,model=self.model,status="received",prompt=s["prompt"],
                 prompt_sha256=sha256(s["prompt"].encode()).hexdigest()))+"\n"
            for i,s in enumerate(steps,1)),encoding="utf-8")
        return path

    def official(self,plan,runs,scores):
        saved=[]
        for c,a,s in runs:
            row=arm_record(self.root/c/a,c,a,plan)
            self.assertEqual(row["status"],s)
            saved.append(row)
        return {"scope":"official_evaluator_unchanged_native_main_traces_development_only",
                "planned_cases":len(plan["assignments"]),
                "diagnostics":{"scope":"native_main_development_label_free","plan_id":plan["plan_id"],
                               "planned_runs":len(plan["assignments"])*len(plan["arms"]),
                               "runs":saved},
                "per_case_metrics":[dict(case=c,arm=a,metrics={"JRA":v}) for c,a,v in scores]}

    def ratings(self,arm):
        mapping=read(self.dest/"private_mapping.json")["mapping"]
        rid=next(r["review_id"] for r in mapping if r["arm"]==arm)
        return {"reviews":[{"review_id":rid,"conditions":{k:{"verdict":"supported",
                 "references":["O001"],"rationale":"fixture"} for k in CONDITIONS},"limitations":"local only"}]}

    def paired(self):
        plan=self.plan(R1_ARMS,[self.case,self.second],stateful=True)
        self.archive(plan,self.case,"native_baseline")
        self.archive(plan,self.case,"native_cdea")
        self.archive(plan,self.second,"native_cdea",status="abstain")
        runs=[(self.case,a,"accept") for a in R1_ARMS]+[(self.second,"native_cdea","abstain")]
        official=self.official(plan,runs,[(self.case,"native_baseline",1),(self.second,"native_cdea",0)])
        return plan,official

    def test_r1_native_provenance_blinding_and_incomplete_denominator(self):
        plan,official=self.paired()
        self.assertEqual(export(self.root,self.dest),{"planned":4,"exported":2,"missing":2,"by_arm":{
            "native_cdea":1,"native_baseline":1}})
        public=read(self.dest/"review_packets.json")
        self.assertEqual(set(public),{"rubric","verdicts","packets"})
        for p in public["packets"]:
            self.assertEqual(set(p),{"review_id","reported_symptom","candidate","observations"})
            for o in p["observations"]:
                self.assertEqual(set(o),{"ref","tool","arguments","observation","status","error"})
        public_text=json.dumps(public)
        for field in (plan["plan_id"],"native_baseline","native_cdea","PRIVATE PROMPT","abstain","JRA"):
            self.assertNotIn(field,public_text)
        self.assertTrue(any(len(p["observations"])==2 for p in public["packets"]))
        result=assess(self.dest,self.ratings("native_cdea"),official)["arms"]
        self.assertEqual(set(result),set(R1_ARMS))
        self.assertEqual(result["native_baseline"]["missing_runs"],1)
        self.assertEqual(result["native_baseline"]["planned"],2)
        self.assertEqual(result["native_cdea"]["planned"],2)
        self.assertEqual(result["native_cdea"]["qualified_accepts_missing_official_score"],1)
        self.assertEqual(result["native_cdea"]["correct_and_qualified_all_planned_lower"],0)
        self.assertEqual(result["native_cdea"]["correct_and_qualified_all_planned_upper"],0.5)

    def test_four_arm_blinding_and_accepted_vs_abstained_drafts(self):
        plan=self.plan(ARMS)
        for arm in ARMS:
            self.archive(plan,self.case,arm,status="abstain" if FLAGS[arm][1] else "accept",
                         draft=FLAGS[arm][1])
        self.assertEqual(export(self.root,self.dest)["exported"],4)
        official=self.official(plan,[(self.case,a,"abstain" if FLAGS[a][1] else "accept") for a in ARMS],
            [(self.case,a,int(not FLAGS[a][1])) for a in ARMS])
        ratings=self.ratings("native_baseline")
        result=assess(self.dest,ratings,official)["arms"]
        self.assertEqual(set(result),set(ARMS))
        self.assertEqual(result["native_baseline"]["correct_and_qualified_all_planned_lower"],1)
        self.assertEqual(result["native_cdea"]["correct_and_qualified_all_planned_upper"],1)
        self.assertEqual(result["native_asrs"]["correct_and_qualified_all_planned_upper"],0)
        ratings["reviews"][0]["conditions"]["M"]["references"]=[]
        with self.assertRaises(ValueError):
            assess(self.dest,ratings,official)

    def test_wrong_official_plan_source_duplicates_and_outside_verified_runs(self):
        plan,official=self.paired()
        export(self.root,self.dest)
        for case in ("plan","scope","duplicate","duplicate_run","unplanned","missing_run","wrong_status","invalid_jra","different_run","different_abstention"):
            with self.subTest(case=case):
                data=deepcopy(official)
                runs=data["diagnostics"]["runs"]
                metrics=data["per_case_metrics"]
                if case=="plan":
                    data["diagnostics"]["plan_id"]="f"*64
                elif case=="scope":
                    data["scope"]="offline_fixture_evaluator_test_not_experiment"
                elif case=="duplicate":
                    metrics.append(dict(metrics[0],metrics={"JRA":0}))
                elif case=="duplicate_run":
                    runs.append(runs[0])
                elif case=="unplanned":
                    metrics[0]["case"]="boutique/example/999"
                elif case=="missing_run":
                    metrics[0]["case"]=self.second
                elif case=="wrong_status":
                    runs[0]["status"]="abstain"
                elif case=="invalid_jra":
                    metrics[0]["metrics"]["JRA"]=0.1
                elif case=="different_run":
                    runs[0]["model_calls"]+=1
                elif case=="different_abstention":
                    runs[-1]["elapsed_seconds"]+=1
                with self.assertRaises(ValueError):
                    assess(self.dest,{"reviews":[]},data)

    def test_mismatch_execution_receipt_or_trace_leaves_no_export(self):
        plan=self.plan(R1_ARMS)
        path=self.archive(plan,self.case,"native_cdea")
        execution=read(path/"execution.json")
        for filename,modify in (
                ("execution.json",lambda rows:dict(rows,plan_id="f"*64)),
                ("execution.json",lambda rows:dict(rows,arm="native_baseline")),
                ("observations.json",lambda rows:[dict(rows[0],observation="altered"),*rows[1:]]),
                ("trace.json",lambda raw:dict(raw,question="altered"))):
            with self.subTest(filename=filename):
                source=read(path/filename)
                write(path/filename,modify(source))
                with self.assertRaises(ValueError):
                    export(self.root,self.dest)
                self.assertFalse(self.dest.exists())
                write(path/filename,source)

    def test_invalid_plan_and_illegal_arm_subset_fail_before_publish(self):
        valid=self.plan(R1_ARMS)
        for case in ("digest","repeat","subset","outside","omitted_flags","malformed_settings"):
            with self.subTest(case=case):
                plan=deepcopy(valid)
                if case=="digest":
                    plan["plan_id"]="f"*64
                else:
                    plan.pop("plan_id")
                    if case=="repeat":
                        plan["assignments"]*=2
                    elif case=="subset":
                        plan["arms"]=["native_baseline","native_asrs"]
                    elif case=="outside":
                        plan["assignments"][0]["case"]="../escaped"
                    elif case=="omitted_flags":
                        plan["arm_flags"]={}
                    elif case=="malformed_settings":
                        plan["settings"]={}
                    plan["plan_id"]=digest(plan)
                write(self.root/"plan.json",plan)
                with self.assertRaises(ValueError):
                    export(self.root,self.dest)
                self.assertFalse(self.dest.exists())

    def test_broken_package_duplicate_review_assignments_or_private_join(self):
        _,official=self.paired()
        export(self.root,self.dest)
        src=self.dest/"private_mapping.json"
        pub=self.dest/"review_packets.json"
        good_private=read(src)
        good_public=read(pub)
        for case in ("wrong_binding","duplicate_review_id","duplicate_assignment","missing_assignment"):
            with self.subTest(case=case):
                private,public=deepcopy(good_private),deepcopy(good_public)
                if case=="wrong_binding":
                    public["packets"][0]["candidate"]["root_cause"]="wrong bundle"
                else:
                    private.pop("packet_binding")
                    if case=="duplicate_review_id":
                        public["packets"].append(public["packets"][0])
                    elif case=="duplicate_assignment":
                        private["missing"].append(dict(private["mapping"][0]))
                    else:
                        private["missing"].pop()
                    private["packet_binding"]=digest({"public":public,"private":private})
                write(src,private)
                write(pub,public)
                with self.assertRaises(ValueError):
                    assess(self.dest,{"reviews":[]},official)

    def test_publish_failure_cleans_incomplete_directory_and_keeps_existing_output(self):
        self.plan(R1_ARMS)
        def fail_on_second(path,value):
            if path.name=="review_template.json":
                raise OSError("synthetic write failure")
            return write(path,value)
        with patch("native_independent_evidence.write",side_effect=fail_on_second):
            with self.assertRaises(OSError):
                export(self.root,self.dest)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        with self.assertRaises(FileExistsError):
            export(self.root,self.dest)
        self.assertTrue(self.dest.exists())


if __name__=="__main__":
    unittest.main()
