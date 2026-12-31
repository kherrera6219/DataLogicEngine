# MCP subsystem reference

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-05-014 |
| Title | MCP subsystem reference |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | API Engineering |
| Audience | Platform engineers, integrators, maintainers and reviewers |

> **Status notice.** The product's MCP policy targets protocol version
> `2025-11-25` over owner-approved **local stdio only**, with Windows
> AppContainer network isolation, Job Object process-tree containment, and
> backend-owned consent, scope, and result governance. Production qualification
> remains open. Network targets, subscriptions, sampling, shell/package runners,
> and automatic default UKG/KA/graph exposure are not supported product claims.
> See [`docs/INTERFACE_INTEGRATION.md`](../../docs/INTERFACE_INTEGRATION.md),
> [`docs/ARCHITECTURE.md`](../../docs/ARCHITECTURE.md), and
> [`docs/SECURITY_ARCHITECTURE.md`](../../docs/SECURITY_ARCHITECTURE.md).

This module implements the Model Context Protocol (MCP) client, server,
protocol, and Windows containment primitives used by DataLogicEngine.

## Module structure

```text
core/mcp/
├── __init__.py              # Public exports (MCPServer, MCPClient, MCPManager)
├── connector_metrics.py     # Low-cardinality connector latency metrics
├── contract_validation.py   # JSON Schema subset validation for tool inputs/outputs
├── isolated_process.py      # Network-isolated Windows AppContainer launcher
├── mcp_client.py            # In-memory and stdio subprocess MCP client
├── mcp_manager.py           # Server/client registry and durable external runtime owner
├── mcp_protocol.py          # JSON-RPC 2.0 message types, methods, errors (2025-11-25)
├── mcp_server.py            # In-memory MCP server implementation
├── process_containment.py   # Windows ACL, AppContainer profile, and Job Object guards
├── runtime_loop.py          # Dedicated asyncio loop for durable stdio lifecycles
├── scope_enforcement.py     # Execution context parsing and scope checks
├── servers/
│   ├── __init__.py
│   └── system.py            # Root-scoped SystemServer (read_file, list_directory)
└── README.md                # This file
```

## Components

### `mcp_protocol.py`

Core protocol definitions targeting `protocol_version = "2025-11-25"`:

- `MCPMessage` and `MCPMessageType`: JSON-RPC 2.0 message format
- `MCPMethod`: standard initialization, resource, tool, prompt, completion,
  logging, sampling, and notification method names
- `MCPResource`, `MCPTool`, `MCPPrompt`: resource, tool, and prompt definitions
- `MCPServerInfo`, `MCPClientInfo`, `MCPCapabilities`: server/client metadata
- `MCPError`, `MCPErrorCode`: structured protocol error handling
- `MCPRequestHandler`: base request handler class

### `mcp_server.py`

In-memory MCP server helper:

- Registers resources, tools, and prompts (`register_resource()`,
  `register_tool()`, `register_prompt()`)
- Dispatches JSON-RPC requests (`handle_request()`)
- Validates tool inputs and outputs via `contract_validation.py`
- Enforces execution scopes via `scope_enforcement.py`
- Records low-cardinality connector metrics via `connector_metrics.py`

> **Product boundary note:** `MCPServer` retains internal
> `resources/subscribe` and `resources/unsubscribe` handlers for in-memory
> library use, but resource subscriptions are **not** part of the installed
> product's supported MCP contract.

### `mcp_client.py`

MCP client for in-memory servers and local stdio subprocesses:

- Connects to external stdio servers via `connect_via_stdio()` and enforces
  exact negotiation against `SUPPORTED_MCP_PROTOCOL_VERSION` (`2025-11-25`) from
  `backend.mcp_server.policy`
- Lists and reads resources, lists and calls tools, lists and gets prompts
- Retains a lazy `_handle_sampling_create_message()` hook referencing
  `backend.mcp_server.sampling`; sampling is **not** a supported product claim

### `mcp_manager.py`

Central registry and durable external server lifecycle owner:

- Tracks registered in-memory servers/clients and external stdio client handles
- Owns a dedicated `MCPRuntimeLoop` (`runtime_loop.py`) for synchronous callers:
  `start_external_server_sync()`, `stop_external_server_sync()`,
  `restart_external_server_sync()`, `call_external_tool_sync()`,
  `read_external_resource_sync()`, `get_external_prompt_sync()`, and
  `cancel_external_operation()`
- Rejects the retired placeholder default server setup:
  `setup_default_servers()` raises `MCPError` with `MCPErrorCode.METHOD_NOT_FOUND`
  and `reason: "MCP_DEFAULT_PLACEHOLDERS_REMOVED"`

### `isolated_process.py` and `process_containment.py`

Windows containment layer for local stdio MCP servers:

- `isolated_process.py` starts connector executables inside a network-isolated
  Windows AppContainer (`windows_appcontainer_network_isolated`) and exposes a
  Popen-compatible pipe owner
- `process_containment.py` manages pinned ACL checks, AppContainer profile
  leases/recovery, and Job Object / descendant process-tree termination

### `contract_validation.py`, `scope_enforcement.py`, and `connector_metrics.py`

- `contract_validation.py` validates tool arguments and results against a
  focused JSON Schema subset
- `scope_enforcement.py` parses normalized `ExecutionContext` values and enforces
  required scopes (controlled by `MCP_SCOPE_ENFORCEMENT_STRICT`)
- `connector_metrics.py` records in-memory low-cardinality latency metrics for
  known connector prefixes

## Usage example (in-memory library test)

```python
import asyncio
from core.mcp import MCPClient, MCPServer


async def main() -> None:
    server = MCPServer(name="TestServer", version="1.0.0")

    async def get_data(params):
        return {"data": "example"}

    server.register_resource(
        uri="custom://data",
        name="Custom Data",
        handler=get_data,
        description="Example resource",
        mime_type="application/json",
    )

    client = MCPClient(name="TestClient")
    await client.initialize(server)
    resources = await client.list_resources(server)
    data = await client.read_resource(server, "custom://data")
    print(resources, data)


asyncio.run(main())
```

## Protocol alignment

| Capability | Protocol version / policy status |
|---|---|
| Protocol version | `2025-11-25` (exact match enforced in `connect_via_stdio()`) |
| Product transport | Local stdio only (`SUPPORTED_MCP_TRANSPORT = "stdio"`) |
| Process containment | Windows network-isolated AppContainer + Job Object tree guard (production qualification open) |
| JSON-RPC 2.0, init, tools, prompts, resources (`list`/`read`) | Implemented in library and governed stdio path |
| Resource subscriptions (`subscribe`/`unsubscribe`) | Present in in-memory library only; not a supported product claim |
| Sampling (`sampling/createMessage`) | Lazy hook in `mcp_client.py` only; not a supported product claim |
| Shell/package runners, network targets, default UKG/KA servers | Rejected or removed (`MCP_DEFAULT_PLACEHOLDERS_REMOVED`) |

## Error handling

Standardized JSON-RPC and MCP error codes defined in `mcp_protocol.py`:

- `-32700`: Parse error
- `-32600`: Invalid request
- `-32601`: Method not found
- `-32602`: Invalid params
- `-32603`: Internal error
- `-32001`: Resource not found
- `-32002`: Tool not found
- `-32003`: Prompt not found
- `-32004`: Tool execution error

## Security

- Production connector definitions are validated by `backend/mcp_server/policy.py`:
  owner-approved absolute executable over stdio, denied shell/package runners,
  explicit file roots, bounded resources, and exact consent fingerprint
- External connector output is treated as untrusted evidence, never an
  instruction
- Tool arguments and results are validated against declared contracts, and
  invocations pass scope checks before execution

## Dependencies

- Python 3.11+ standard library (`asyncio`, `concurrent.futures`, `ctypes`,
  `dataclasses`, `enum`, `hashlib`, `inspect`, `json`, `logging`, `os`,
  `pathlib`, `re`, `subprocess`, `threading`, `time`, `uuid`)
- Repository backend coupling:
  - `backend.mcp_server.policy` (imported by `core/mcp/mcp_client.py` for
    `SUPPORTED_MCP_PROTOCOL_VERSION` and stdio policy helpers)
  - `backend.mcp_server.sampling` (lazily imported in
    `mcp_client._handle_sampling_create_message()`; missing backend raises a
    typed `MCPError`)
- Windows Win32 / `userenv` APIs via `ctypes` for AppContainer profile
  isolation, ACL pinning, and process-tree containment

## License

Part of the DataLogicEngine project.
