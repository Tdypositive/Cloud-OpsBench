# Archived optional admission probes

These seven files were moved byte-for-byte from `runtime/` at a82669b. They are optional lab micro-experiments, not required for Cloud-OpsBench snapshot replay or the main CDEA/ASRS experiment. Do not run them on production. In ADMISSION_PROBE.md, use this directory instead of the historical `runtime/` working directory. No cluster actions are triggered by moving these files.

Local regression command (no cluster required):

```sh
python -m unittest discover -s research/rca_evidence/legacy/admission_probe -p 'test_*.py' -v
```
