# Changelog

All notable changes to `gpu-lease`. The version in `pyproject.toml` and in `CITATION.cff` matches the newest entry.

## 0.1.1, 2026-12-26

The documentation is extended. The tool does not change.

- The README has sections for the reason, the features, the security notes and the citation.
- The repository has a changelog, a contributing guide, a security policy, a code of conduct, a citation file and templates for issues and pull requests.

## 0.1.0, 2026-12-26

The first version on PyPI.

- `gpu-lease run` holds one lock for one GPU while a command runs, and names the holder when the GPU is busy. The kernel frees the lock when the job ends or crashes.
- `gpu-lease yield` lets a batch job step aside between its own steps when another job has asked with `gpu-lease want`.
- `held`, `check` and `status` show who has the GPU, and whether a leftover process still keeps the lock.
