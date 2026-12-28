"""Offline timing guards and paired loss accounting."""
import json
import unittest
from unittest.mock import patch
from controller87 import anchors, positive_log, fixed, summary, EMPTY, ARMS


def step(tool, raw, **kwargs):
    return dict(action_name=tool, observation=raw, **kwargs)


POD = step("GetResources", "inventory")
QUIET = step("GetAlerts", EMPTY)
ERROR = step("GetErrorLogs",json.dumps(json.dumps(
    dict(total_errors=1, patterns=[dict(count=1,sample="request timed out")]))))


def trigger(*seq):
    steps = [POD, *seq]
    return anchors(steps,[dict(status="observed") for _ in steps],1,"n")


class Timing(unittest.TestCase):
    def test_positive_order(self):
        self.assertEqual(trigger(QUIET, ERROR),dict(pods=1,quiet=2,log=3))

    def test_delayed_alert(self):
        self.assertEqual(trigger(POD, QUIET, ERROR)['quiet'],3)

    def test_no_retroactive_log(self):
        self.assertNotIn('log',trigger(ERROR,QUIET))

    def test_active_blocks(self):
        self.assertEqual(trigger(step("GetAlerts","active"),QUIET,ERROR),dict(pods=1))

    def test_unknown_not_empty(self):
        for raw in ("",None,"No data","Error: "+EMPTY):
            self.assertEqual(trigger(step("GetAlerts",raw),ERROR),dict(pods=1))

    def test_wrong_scope(self):
        for x in (QUIET,ERROR):
            result=trigger(dict(x,action_input={"namespace":"other"})) if x==QUIET else trigger(
                QUIET,dict(x,action_input={"namespace":"other"}))
            self.assertNotIn("log",result)
        self.assertNotIn("quiet",trigger(dict(QUIET,action_input={"namespace":"other"})))

    def test_bad_receipt(self):
        self.assertNotIn('quiet',trigger(dict(QUIET,error="failed")))
        self.assertFalse(positive_log(ERROR,"unknown","n"))
        self.assertFalse(positive_log(dict(ERROR,error="failed"),"observed","n"))

    def test_first_only(self):
        self.assertEqual(trigger(QUIET,QUIET,ERROR,ERROR),dict(pods=1,quiet=2,log=4))

    def test_success_lines(self):
        for raw in ['No error logs found','{"total_errors":0}', '["info"]','{"total_errors":3,"patterns":null}']:
            self.assertNotIn("log",trigger(QUIET,step("GetErrorLogs",raw)))

    def test_recent_structured(self):
        self.assertIn("log",trigger(QUIET,step("GetRecentLogs",str(['{"severity":"error"}']))))
        self.assertNotIn("log",trigger(QUIET,step("GetRecentLogs",str(['{"message":"no error"}']))))

    def test_prefix_invariance(self):
        for suffix in (ERROR,POD,step("GetAlerts","active")):
            self.assertEqual(trigger(QUIET,ERROR,suffix),trigger(QUIET,ERROR))

    def test_handoff_does_not_copy_future(self):
        with patch("controller87.proc",side_effect=lambda a,s:dict(actions=s)):
            path=fixed(None,[1,2,3,4,5],[],{"pods":dict(at=1,walk=[dict(receipt="r")])},{"r":9})[4]
        self.assertEqual(path["pods"]["actions"],[1,9])
        self.assertEqual(path["quiet"]["actions"],[1,2,3,4])

    def test_denominator_and_swaps(self):
        w=dict(paired=True,original=['obj'],after=[],gain=[1],lost=[2],lost_sources=['T'],
               old=dict(mc=.5,ecr=True),new=dict(mc=.5,ecr=False))
        a=dict(id=1,case=1,group='correct',sent={x:dict(requests_checked=2) for x in ARMS},
               arms={x:dict(reads=1,windows=[w]) for x in ARMS})
        b=dict(a,id=2,sent={'pods':a['sent']['pods']},
               arms={'pods':dict(reads=1,windows=[dict(paired=False,after=[])])})
        result=summary([a,b])
        self.assertEqual(result['common_correct']['n'],1)
        count=result['all_correct_active']['pods']['one']
        self.assertEqual(count['paired'],1)
        self.assertEqual(count['mc_down'],[])
        for key in ('lost_milestones','gained_milestones','closure_lost','lost_object'):
            self.assertEqual(count[key],[1])


if __name__=="__main__":
    unittest.main()
