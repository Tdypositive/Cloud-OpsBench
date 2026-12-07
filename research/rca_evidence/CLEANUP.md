# Runtime cleanup status

Base: a82669b. This branch changes organization before changing algorithms.
The original agents, benchmark data, knowledge files, and frozen pilot archive
remain unchanged.

- Main entry: runtime/run_agent.py. Its archived engine is still required.
- Optional live admission probes: legacy/admission_probe/ (byte-for-byte move).
- The old v0.2 prototype and its tests still live at the research root; do not
  delete or move them until archive imports and shared knowledge paths are audited.
- The original archive is a reproducibility record, not a disposable cache.

From the repository root, use separate Python processes:

```sh
python -m unittest discover -s research/rca_evidence -p 'test_*.py' -v
python -m unittest discover -s research/rca_evidence/runtime -p 'test_*.py' -v
python -m unittest discover -s research/rca_evidence/legacy/admission_probe -p 'test_*.py' -v
python research/rca_evidence/runtime/audit_runtime_imports.py
```

The last command runs the existing frozen smoke replay with an origin inventory
of Python modules before and after replay. It needs the full checkout, including
the pilot archive and official agent, and runtime dependencies. It does not
make model API calls. The report includes actual loaded paths and SHA-256 values,
archive manifest hashes and other visible top-level import candidates. A
mismatch can be due to the existing temporary path migration; investigate it,
do not treat it as permission to rewrite history.

An observed import list is only a lower bound. It does not prove that unseen
branches are unused. Next, inspect the listed sources and their static/dynamic
imports, migrate required sources with origin provenance, and compare the
frozen smoke outputs before replacing the archive-backed loader.
