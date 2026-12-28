import json
import unittest
from performance_code_scope import listed_paths, source_scope


class CodeScopeTest(unittest.TestCase):
    def listing(self, paths=("entry.go","lib/helper.go"),app="demo"):
        return json.dumps({"service":app,"root":"code/"+app,"files":[{"path":p} for p in paths]})

    def row(self, ref,tool,raw,app="demo",path=None,status="observed"):
        args={"app_name":app}
        if path is not None:
            args["file_path"]=path
        return ref,tool,args,status,raw

    def test_listing_bound_to_app_and_safe_unique_paths(self):
        self.assertEqual(listed_paths(self.listing(),"demo"),["entry.go","lib/helper.go"])
        for paths in (("entry.go","entry.go"),("../x",),("/tmp/x",),("a/../x",),
                      ("a//b",),("a\\b",),()):
            self.assertIsNone(listed_paths(self.listing(paths),"demo"))
        self.assertIsNone(listed_paths(self.listing(app="other"),"demo"))

    def test_source_scope_only_earlier_listing_and_exact_app(self):
        a=self.row(1,"GetSourceCode","package demo",path="entry.go")
        listing=self.row(2,"ListCodeFiles",self.listing())
        b=self.row(3,"GetSourceCode","package demo",path="lib/helper.go")
        foreign=self.row(4,"GetSourceCode","package demo",app="other",path="entry.go")
        unlisted=self.row(5,"GetSourceCode","package demo",path="unknown.go")
        rows=[a,listing,b,foreign,unlisted]
        scope=source_scope(rows,"demo")
        self.assertEqual(scope["status"],"partial_listed_sources_observed")
        self.assertEqual(scope["source_refs"],[3])
        self.assertEqual(scope["attempted_count"],1)
        rows.append(self.row(6,"GetSourceCode","package demo",path="entry.go"))
        scope=source_scope(rows,"demo")
        self.assertEqual(scope["status"],"all_listed_sources_observed")
        self.assertEqual(scope["source_refs"],[3,6])
        self.assertNotIn("entry.go",str(scope))
        self.assertIn("not_code_defect_exclusion",scope["scope"])

    def test_conflicts_and_unavailable_source_not_complete(self):
        listing=self.row(1,"ListCodeFiles",self.listing())
        a=self.row(2,"GetSourceCode","package demo",path="entry.go")
        b=self.row(3,"GetSourceCode","Error: unavailable",path="lib/helper.go",status="error")
        self.assertEqual(source_scope([listing,a,b],"demo")["observed_count"],1)
        c=self.row(4,"GetSourceCode","package other",path="entry.go")
        self.assertEqual(source_scope([listing,a,b,c],"demo")["status"],"conflicting_source")
        d=self.row(5,"ListCodeFiles",self.listing(("entry.go",)))
        self.assertEqual(source_scope([listing,a,b,c,d],"demo")["status"],"conflicting_listing")
        self.assertEqual(source_scope([],"demo")["status"],"listing_not_requested")


if __name__=="__main__":
    unittest.main()
