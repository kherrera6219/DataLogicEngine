#!/usr/bin/env python3
"""Run the startup profile check against the supplied process environment.

The command does not read .env files, resolve vault references, construct an
application, probe services or confer release approval. Exit 0 indicates that
the declarations are compatible. Startup must still resolve and verify them.
"""

import json
import os
import sys
from pathlib import Path


def main() -> int:
    if __name__ == "__main__":
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

    from backend.runtime.production_profile import assess_production_profile

    decision = assess_production_profile(os.environ)
    print(json.dumps(decision, sort_keys=True))
    return 0 if decision["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
