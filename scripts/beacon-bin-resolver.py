#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resolve BEACON_BIN + evaluate PATH health for install Skills.",
    )
    parser.add_argument(
        "--install-root",
        default="",
        help="Path to the beacon source checkout (= candidate <root>/bin/beacon).",
    )
    parser.add_argument(
        "--no-path-fallback",
        action="store_true",
        help="Do not fall through to bare `beacon` on PATH (= last resort).",
    )
    args = parser.parse_args()

    own_root = Path(__file__).resolve().parent.parent
    lib_dir = str(own_root / "lib")
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import beacon_bin_resolver as resolver

    install_root = args.install_root or str(own_root)

    result = resolver.resolve_beacon_bin(
        env_bin=os.environ.get("BEACON_BIN", ""),
        install_root=install_root,
        allow_path_fallback=not args.no_path_fallback,
    )
    print(json.dumps(result.to_dict(), ensure_ascii=False))
    return 0 if result.verdict in ("ok", "soft_warn") else 1


if __name__ == "__main__":
    sys.exit(main())
