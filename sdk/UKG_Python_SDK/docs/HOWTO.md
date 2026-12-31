# Python SDK how-to

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-05-022 |
| Title | Python SDK how-to guide |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | API Engineering |
| Audience | Python integrators, maintainers and reviewers |

## Prerequisite

Install `ukg-sdk` `0.9.0` (per [`pyproject.toml`](../pyproject.toml)) and run
an installed or development DataLogicEngine backend with its model providers
configured through the application. The SDK does not accept custody of provider
credentials and does not execute KAs, DMRF, DSQP, retrieval, or TruthCore
locally.

## Governed request

```python
import asyncio
from ukg_sdk import UKGOverlay


async def main():
    sdk = UKGOverlay(
        base_url="http://127.0.0.1:5000/api/v1",
        api_key="your-client-key",
    )
    result = await sdk.run(
        query="Review this policy against the retrieved controls.",
        mode="enhanced",
        session_id="optional-session-uuid",
        meta={"workspace": "policy-review"},
    )
    if not result["ok"] and result.get("queued"):
        print("Queued for owner review:", result["trace_id"])
        return
    print(result["answer"])
    print(result["trace_id"], result["governance_score"])


asyncio.run(main())
```

`governance_score` holds the gateway's measured governance score, or `None` if
unmeasured. `confidence` remains as a deprecated alias holding the same value.

Supported modes are `standard`, `enhanced`, `local_review`, and `simulation`.
Simulation currently returns the explicit Phase 10 capability boundary rather
than invoking the legacy simulation stack.

## General API client

```python
from ukg_sdk import UKGClient

with UKGClient(base_url="http://127.0.0.1:5000/api/v1") as client:
    sessions = client.sessions.list()
    page = client.gateway.runs_page(limit=20)
```

## Compatibility names

`TruthEngine`, `TruthEngineAPI`, and `WorkflowRunner.run_local_stub()` remain for
source compatibility. The first two call the installed governed endpoint. The
workflow helper only previews tier configuration and never produces a provider
answer.

Passing a `provider` argument to `UKGOverlay` is ignored and recorded as a
compatibility warning. There are no client-side provider adapter modules
(`ukg_sdk/providers/`) in this package. New code should configure providers in
DataLogicEngine and pass only client policy inputs such as requested mode/model
where authorized.
