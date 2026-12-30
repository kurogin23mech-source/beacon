from __future__ import annotations

import os
import sys
from pathlib import Path


def find_beacon_root(start: Path | None = None) -> Path | None:
    d = (start or Path.cwd()).resolve()
    while True:
        if any((d / ".beacon" / m).is_file() for m in ("project.json", "cloud.json")):
            return d
        parent = d.parent
        if parent == d:
            return None
        d = parent


def main(argv: list[str] | None = None) -> int:
    root = find_beacon_root()
    if root is None:
        return 1
    sys.stdout.write(str(root) + os.linesep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
