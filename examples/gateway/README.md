# DataLogicEngine Client Gateway Examples

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-05-015 |
| Title | Client Gateway integration examples |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | API Engineering |
| Audience | Application integrators, SDK users, maintainers and reviewers |

## Overview

These examples call an installed same-host `dle-gateway.v1` service. Create a
least-privilege client in **Settings → Client Gateway**, copy the `ukg_` key once,
and place it in the `DATALOGICENGINE_API_KEY` environment variable. Never paste
an OpenAI, Anthropic, or Google provider credential into a client application.

## Examples

| Example | Use case |
|---|---|
| `powershell_business_app.ps1` | Normal Windows business application using native sync chat. |
| `python_chatbot.py` | Minimal chatbot with the supported Python SDK. |
| `typescript_agent.mjs` | Agent/service call with the supported TypeScript SDK. |
| `python_background_service.py` | Durable background run, polling, result read, and cancellation pattern. |
| `python_openai_compat.py` | Bounded OpenAI client shape using a DataLogicEngine virtual model. |

## Network boundary and qualification

The default endpoint is loopback. Private-network use is disabled and not
qualified; there is no current private-gateway runbook that authorizes turning
it on. The required signed two-machine TLS/firewall acceptance is listed in
[`docs/INTERFACE_INTEGRATION.md`](../../docs/INTERFACE_INTEGRATION.md) and
[`docs/ADMINISTRATOR_OPERATIONS_GUIDE.md`](../../docs/ADMINISTRATOR_OPERATIONS_GUIDE.md).
