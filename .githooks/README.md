# Git Hook Setup

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-07-018 |
| Title | Git hooks setup reference |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | Platform Engineering |
| Audience | Contributors and maintainers working in local clones |

Enable repository-managed hooks:

```powershell
git config core.hooksPath .githooks
```

Current hook coverage:

1. `pre-commit`: runs [`scripts/dev/run_precommit_checks.py`](../scripts/dev/run_precommit_checks.py) (Python lint + frontend lint + frontend typecheck).
