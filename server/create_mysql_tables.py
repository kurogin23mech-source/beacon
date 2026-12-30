#!/usr/bin/env python3
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mysql_client import TABLES, create_mysql_tables


def main() -> int:
    created = create_mysql_tables()
    print(f"[create_mysql_tables] done. {created} created, "
          f"{len(TABLES) - created} already present "
          f"({len(TABLES)} tables total).", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
