"""``python -m dqlitetestlib.ready ADDRESS...``: block until the cluster at these
addresses has a leader and every one of them is a voter."""

from __future__ import annotations

import asyncio
import sys

from dqlitetestlib.cluster_control import TestClusterControl


def main(argv: list[str]) -> int:
    addresses, timeout = argv[1:], 60.0
    if not addresses:
        print("usage: python -m dqlitetestlib.ready ADDRESS...", file=sys.stderr)
        return 2
    try:
        asyncio.run(TestClusterControl(addresses).wait_for_voters(len(addresses), timeout=timeout))
    except RuntimeError as exc:
        print(f"cluster not ready: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
