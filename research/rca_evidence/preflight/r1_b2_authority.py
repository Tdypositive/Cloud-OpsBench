"""GitHub-authenticated first-only R1 release on the reviewed protected ref.

The repository owner/installing reviewer is trusted, not an adversary. The
single corrected release tree must be independently compared before advancing B2.
Workflow cannot pin its own SHA in itself; authenticated event and API bind
that SHA after publication, and the exact reviewed path list is immutable.
"""
import json
from pathlib import Path
import re
from urllib.parse import quote, urlencode

import r1_terminal_history as h
from r1_practical_preflight import (API, BRANCH, DETAIL, EFFECTIVE, REF, REPO, RULE_ID,
                                    Read, administrator_digest, validate_current)
from route_cdea_live_guard import Denied

BASE="7ad3fc4febb77ee71595107eaa3da1e66de18fd3"
PROOF_B1="cb99745c4d59ca10acb2b4bd59c8dc1993cfdba9"
PRIOR_NO_CALL_RUN=50025756296
PRIOR_NO_CALL_JOB=154210396897
PRIOR_NO_CALL_TREE="cc2542d69ba1b73177921e6fc30b64acca309d9c"
ACTOR=("Tdypositive",150166460,"User")
REPO_ID=1476935458
WORKFLOW=".github/workflows/rca-r1-conservative-first-release.yml"
PLAN_RUN=50023568293
PLAN_JOB=154202914601
PLAN_ARTIFACT=17100352388
PLAN_ARTIFACT_DIGEST="sha256:6740b46ca6457952b0db189dc8e8bbe2c9bcab6191c3102254d999033675c3de"
PLAN_REPORT_SHA256="262274fee8789480fa16d49cc88828fdd7914e81886c54d008163fb6c45ac7fd"
POLICY="52c38b8479816c47c236c6defc988c21f833b9082b1df9ae808bb36f4bf376e6"
THREAT_MODEL="concurrent_or_accidental_git_update_trusted_admin"
PATHS=tuple([".github/workflows/rca-r1-conservative-first-release.yml","research/rca_evidence/preflight/r1_b2_authority.py","research/rca_evidence/preflight/r1_b2_entry.py"])
ADMIN={
"id":29790445,"target":"branch","source_type":"Repository","source":"Tdypositive/Cloud-OpsBench",
"name":"RCA experiment ledger linear history","enforcement":"active","bypass_actors":[],
"conditions":{"ref_name":{"include":[REF],"exclude":[]}},
"rules":[{"type":"deletion"},{"type":"non_fast_forward"},{"type":"required_linear_history"}],
"node_id":"RRS_lACqUmVwb3NpdG9yec5YCD8izgHGkO0","created_at":"2026-12-17T18:31:24.014+09:00",
"updated_at":"2026-12-17T18:31:24.044+09:00","current_user_can_bypass":"never"}
INITIAL=Read(DETAIL,200,True,json.dumps(ADMIN,sort_keys=True).encode())
META={"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","Cache-Control":"no-cache"}


def external_json(response,url,*,paginate=False):
    h.require(response.status_code==200 and str(response.url)==url and not response.history
              and (not paginate or not response.headers.get("link")) and len(response.content)<=2_000_000)
    return Read(url,200,True,response.content).at(url)


def is_actor(d):
    return type(d) is dict and (d.get("login"),d.get("id"),d.get("type"))==ACTOR


def is_repo(d):
    return type(d) is dict and d.get("full_name")==REPO and d.get("id")==REPO_ID


def event_anchor(env):
    e=json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    head=env.get("GITHUB_SHA")
    run=env.get("GITHUB_RUN_ID")
    h.require(env.get("GITHUB_EVENT_NAME")=="push" and env.get("GITHUB_REF")==REF and
       env.get("GITHUB_RUN_ATTEMPT")=="1" and env.get("GITHUB_ACTOR_ID")==str(ACTOR[1]) and
       env.get("GITHUB_REPOSITORY")==REPO and env.get("GITHUB_REPOSITORY_ID")==str(REPO_ID) and
       env.get("GITHUB_WORKFLOW_REF")==REPO+"/"+WORKFLOW+"@"+REF and
       env.get("GITHUB_WORKFLOW_SHA")==head and re.fullmatch(r"[a-f0-9]{40}",head or "") and
       re.fullmatch(r"[1-9][0-9]*",run or "") and head not in (BASE,h.SOURCE) and
       e.get("ref")==REF and e.get("before")==BASE and e.get("after")==head and
       is_repo(e.get("repository")) and is_actor(e.get("sender")) and
       all(e.get(k) is False for k in ("created","deleted","forced")))
    return dict(plan_id=h.FIRST,algorithm_revision=h.SOURCE,launcher_commit=head,
                run_id=run,attempt=1,cap=h.LIMIT,planned=4)


class Authority:
    """Authenticated live metadata reader, never receives a provider credential."""
    def __init__(self, client, anchor):
        self.client, self.anchor = client, anchor.copy()
        self.head=self.anchor["launcher_commit"]
        self.run=int(self.anchor["run_id"])

    def get_full(self, suffix):
        url=API+suffix
        return external_json(self.client.get(url,headers=META),url,paginate=True)

    def verify_rule(self):
        h.require(administrator_digest(INITIAL)==POLICY)
        def read(url):
            r=self.client.get(url,headers=META)
            h.require(r.status_code==200 and str(r.url)==url and not r.history and
                      not r.headers.get("link") and len(r.content)<=200_000)
            return Read(url,200,True,r.content)
        return validate_current(read(DETAIL),read(EFFECTIVE),admin_response=INITIAL,
                                independently_pinned_digest=POLICY)

    def verify_launch(self, *, starting):
        launch=self.get_full("/actions/runs/"+str(self.run))
        h.require(launch.get("id")==self.run and launch.get("head_sha")==self.head and
                  launch.get("head_branch")==BRANCH and launch.get("path")==WORKFLOW and
                  launch.get("status")=="in_progress" and launch.get("run_attempt")==1 and
                  launch.get("event")=="push" and is_actor(launch.get("actor")) and
                  is_actor(launch.get("triggering_actor")) and is_repo(launch.get("repository")))
        if not starting:
            return
        query=urlencode({"head_sha":self.head,"event":"push","per_page":100})
        runs=self.get_full("/actions/runs?"+query)
        # A different workflow (even zero-fee) is not silently accepted for this child.
        h.require(runs.get("total_count")==1 and [a.get("id") for a in runs["workflow_runs"]]==[self.run])
        commit=self.get_full("/commits/"+self.head)
        h.require(commit.get("sha")==self.head and [p["sha"] for p in commit["parents"]]==[BASE])
        seen=tuple(sorted(p["filename"] for p in commit["files"]))
        h.require(seen==PATHS and all(p["status"]=="modified" for p in commit["files"]))
        previous_tree=self.get_full("/commits/"+BASE)
        h.require(previous_tree.get("sha")==BASE and
                  [p["sha"] for p in previous_tree["parents"]]==[PROOF_B1] and
                  previous_tree["commit"]["tree"]["sha"]==PRIOR_NO_CALL_TREE)
        dead=self.get_full("/actions/runs/"+str(PRIOR_NO_CALL_RUN))
        h.require(dead.get("id")==PRIOR_NO_CALL_RUN and dead.get("head_sha")==BASE and
                  dead.get("status")=="completed" and dead.get("conclusion")=="failure" and
                  dead.get("run_attempt")==1 and dead.get("event")=="push" and dead.get("path")==WORKFLOW and
                  is_actor(dead.get("actor")) and is_repo(dead.get("repository")))
        closed=self.get_full("/actions/runs/"+str(PRIOR_NO_CALL_RUN)+"/jobs?filter=latest&per_page=100")
        h.require(closed.get("total_count")==1 and len(closed["jobs"])==1)
        job=closed["jobs"][0]
        h.require(job.get("id")==PRIOR_NO_CALL_JOB and job.get("run_id")==PRIOR_NO_CALL_RUN and
                  job.get("status")=="completed" and job.get("conclusion")=="failure" and
                  job.get("name")=="guarded-r1")
        relevant={
            "Authenticate exact launch, live branch protections, untouched ledger and B1 proof":"success",
            "Execute exactly the frozen four arms with durable per-request 30M journal":"failure",
            "Score completed arms only with unchanged official evaluator":"skipped",
        }
        # GitHub lists both same-named checkout and post-checkout steps.
        for name, result in relevant.items():
            h.require([s.get("conclusion") for s in job["steps"] if s.get("name")==name]==[result])
        old_artifacts=self.get_full("/actions/runs/"+str(PRIOR_NO_CALL_RUN)+"/artifacts?per_page=100")
        h.require(old_artifacts.get("total_count")==0 and old_artifacts["artifacts"]==[])
        # A live election also demands the exact pre-B2 ledger bytes, so neither
        # a prior claim nor any risk from an uncertain provider call can be erased.
        pre=self.get_full("/commits/"+PROOF_B1)
        h.require(pre.get("sha")==PROOF_B1 and [p["sha"] for p in pre["parents"]]==[h.SOURCE] and
                  pre["commit"]["tree"]["sha"]=="5909883ef07958cca71529a72ee45ebf2b84a15f")
        earlier=self.get_full("/actions/runs/"+str(PLAN_RUN))
        h.require(earlier.get("id")==PLAN_RUN and earlier.get("head_sha")==PROOF_B1 and
                  earlier.get("status")=="completed" and earlier.get("conclusion")=="success" and
                  earlier.get("event")=="push" and earlier.get("run_attempt")==1 and
                  earlier.get("path")==".github/workflows/rca-r1-native-zero-fee-preflight.yml" and
                  is_repo(earlier.get("repository")) and is_actor(earlier.get("actor")))
        jobs=self.get_full("/actions/runs/"+str(PLAN_RUN)+"/jobs?filter=latest&per_page=100")
        h.require(jobs.get("total_count")==1 and len(jobs["jobs"])==1)
        job=jobs["jobs"][0]
        h.require(job.get("id")==PLAN_JOB and job.get("run_id")==PLAN_RUN and
                  job.get("status")=="completed" and job.get("conclusion")=="success" and job.get("name")=="native-smoke")
        art=self.get_full("/actions/runs/"+str(PLAN_RUN)+"/artifacts?per_page=100")
        h.require(art.get("total_count")==1 and len(art["artifacts"])==1)
        artifact=art["artifacts"][0]
        h.require(artifact.get("id")==PLAN_ARTIFACT and artifact.get("size_in_bytes")==506 and
                  artifact.get("name")=="first-r1-native-zero-fee-proof" and
                  artifact.get("digest")==PLAN_ARTIFACT_DIGEST and artifact.get("expired") is False and
                  artifact.get("workflow_run",{}).get("id")==PLAN_RUN and
                  artifact["workflow_run"].get("head_sha")==PROOF_B1)
        self.verify_rule()
