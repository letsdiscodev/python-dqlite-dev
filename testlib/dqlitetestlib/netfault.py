"""Partitioning the test cluster's nodes.

The nodes share the network namespace of the ``dqlite-net`` container (see
``cluster/docker-compose.yml``), which carries iptables. Rules are installed there; nothing
is changed on the host, and the rules go away with the container.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Sequence
from typing import Final

from dqlitetestlib.cluster_control import TestClusterControl, _run_docker

__all__ = ["NetfaultCluster"]

_NET_CONTAINER: Final = "dqlite-net"
_DEFAULT_ADDRESSES: Final = ("127.0.0.1:9001", "127.0.0.1:9002", "127.0.0.1:9003")


class NetfaultCluster:
    """The test cluster, with the means to partition it. ``addresses`` are the nodes'
    advertised addresses, as ``find_leader`` reports them."""

    def __init__(self, addresses: Sequence[str] = _DEFAULT_ADDRESSES) -> None:
        self.addresses: Final = list(addresses)
        self.control: Final = TestClusterControl(self.addresses)

    def up(self) -> None:
        """Clear rules a killed run may have left and wait for a formed cluster: before
        every node is a voter, a partition changes nothing."""
        _iptables("-F", "INPUT")
        asyncio.run(self.control.wait_for_voters(len(self.addresses)))

    def down(self) -> None:
        _iptables("-F", "INPUT")

    @contextlib.asynccontextmanager
    async def isolate_from_followers(self, leader_address: str) -> AsyncIterator[None]:
        """Stop the leader from hearing the other nodes, while they still hear it.

        A write the leader accepts meanwhile reaches the followers, but their
        acknowledgements do not come back: the leader steps down and fails the write with
        "leadership lost", then a follower that holds the entry is elected and commits it.
        The client is not a node, so its own connection to the leader keeps working.

        On exit the partition is lifted and the node leads again, as other tests expect.
        """
        if leader_address not in self.addresses:
            raise ValueError(f"{leader_address!r} is not one of {self.addresses!r}")
        original = await self.control.current_leader_node()
        port = leader_address.rpartition(":")[2]
        # Node-to-node traffic is loopback from 127.0.0.1; the tests' connections are
        # forwarded from 127.0.0.2 (cluster/net/forward.sh) and so pass.
        rule = ("INPUT", "-i", "lo", "-p", "tcp", "-s", "127.0.0.1", "--dport", port, "-j", "DROP")
        try:
            await asyncio.to_thread(_iptables, "-A", *rule)
            yield
        finally:
            await asyncio.to_thread(_iptables, "-F", "INPUT")
            await self.control.restore_leader(original)


def _iptables(*args: str) -> None:
    _run_docker("exec", _NET_CONTAINER, "iptables", *args)
