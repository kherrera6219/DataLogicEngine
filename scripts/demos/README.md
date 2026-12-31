# Demo Scripts

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-07-016 |
| Title | Demonstration scripts guide |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | Platform Engineering |
| Audience | Developers and maintainers exploring historical demo scripts |

> **Historical developer demonstrations (reviewed 2026-09-27).** These scripts
> are not the installed governed request path, release qualification, or a
> supported way to configure provider credentials. Use the product UI and
> client-gateway examples for current workflows; any demo result is local
> engineering evidence only.

This directory contains demonstration scripts for the DataLogicEngine Universal Knowledge Graph system.

## Directory Structure

```
demos/
├── ka/                    # Knowledge Algorithm demos
│   ├── run_ka_demo.py
│   ├── run_ka_master_demo.py
│   └── run_ka_orchestration_demo.py
│
├── layers/                # Layer-specific demos
│   ├── run_layer1_demo.py
│   ├── run_layered_database_demo.py
│   ├── run_ukg_layer7_demo.py
│   ├── run_ukg_layer8_demo.py
│   └── run_ukg_layer9_10_demo.py
│
├── simulation/            # Simulation system demos
│   ├── run_ukg_simulation_demo.py
│   ├── run_quad_demo.py
│   ├── quad_demo.py
│   └── ukg_simulation_demo.py
│
├── compliance/            # Compliance and regulatory demos
│   ├── run_regulatory_compliance_demo.py
│   ├── run_refinement_workflow_demo.py
│   └── security_compliance_demo.py
│
└── standalone/            # Standalone execution demos
    ├── run_standalone.py
    ├── run_standalone_demo.py
    ├── run_ukg_standalone.py
    ├── run_ukg_13axis_demo.py
    └── run_ukg_demo.py
```

## Running Demos

All demos should be run from the project root directory:

```powershell
# Knowledge Algorithm demos
python scripts/demos/ka/run_ka_demo.py
python scripts/demos/ka/run_ka_master_demo.py

# Layer demos
python scripts/demos/layers/run_layer1_demo.py

# Simulation demos
python scripts/demos/simulation/run_quad_demo.py

# Compliance demos
python scripts/demos/compliance/run_regulatory_compliance_demo.py
```

## Prerequisites

Use the locked Python 3.11 environment from the repository root (PowerShell):

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
```

Do not use unlocked `pip install -r requirements.txt` for reproducible runs.

Do not place production provider keys in a demo `.env`; configure owner
credentials through the installed application's supported settings workflow.
