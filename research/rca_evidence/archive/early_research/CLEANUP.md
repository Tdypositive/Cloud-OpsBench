# Runtime cleanup status

The cleanup branch starts from a82669b. The original agents, benchmark data,
shared knowledge files, scoring code outside the research directory, and frozen
pilot archive remain unchanged.

## Removed obsolete working-tree files

The standalone v0.2 prototype (seven source files and three tests) and eight
optional admission-probe files were removed from the current branch. Their full
contents and original entry points are retained at
[bc60b17](https://github.com/Tdypositive/Cloud-OpsBench/tree/bc60b17b8c32456e808cbc04c3bf4ace60e9fa1a/research/rca_evidence).
For historical reproduction, use a separate checkout of that commit rather than
mixing old modules into the current runtime.

Before removal, workflow 47878789868 passed all 123 unit tests and the frozen
replay. The import audit observed no research-root Python modules and found
114 archived source paths. The observed predicates module came from the archive.
This is evidence for the exercised routes only, not an exhaustive proof about
unseen execution paths. Post-removal regression is required.

## Current validation

```sh
python -m pip install -r research/rca_evidence/runtime/requirements.txt
python -m unittest discover -s research/rca_evidence/runtime -p 'test_*.py' -v
python research/rca_evidence/runtime/audit_runtime_imports.py
python research/rca_evidence/runtime/export_observed_sources.py --out results/observed-sources
```

The runtime audit replays frozen trajectories without model API calls. It records
actual loaded paths, hashes and alternative import candidates. The export utility
recovers the observed archive sources without altering their bytes.

The archive and manifest are still required by runtime/adapters.py and historical
reproduction. Do not delete them. Next, separate reusable runtime logic from
historical experiment runners, migrate verified sources and re-run frozen
trajectories before switching loaders. The current code is not a completed
replacement for the official scorer; the removed v0.2 evaluator is available in
Git history and its historical scoring protocol remains unchanged.
