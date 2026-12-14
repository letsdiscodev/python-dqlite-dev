"""The netfault cluster: three nodes on a private Docker network that tests may partition.

See ``cluster/docker-compose.netfault.yml``. Packet-filter rules are installed in the
nodes' own network namespaces, through the ``fw`` container next to each node; nothing is
changed on the host, and the rules go away with the containers.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Final

from dqlitetestlib.cluster_control import TestClusterControl, _run_docker
from dqlitewire import NodeRole

__all__ = ["NetfaultCluster"]

_COMPOSE_FILE: Final = (
    Path(__file__).resolve().parent.parent.parent / "cluster" / "docker-compose.netfault.yml"
)
_PORT: Final = 9001


class NetfaultCluster:
    def __init__(self) -> None:
        subnet = os.environ.get("DQLITE_NETFAULT_SUBNET", "172.31.93")
        self._hosts: Final = [f"{subnet}.1{n}" for n in (1, 2, 3)]
        self.addresses: Final = [f"{host}:{_PORT}" for host in self._hosts]
        self.control: Final = TestClusterControl(self.addresses)

    def up(self) -> None:
        _compose("up", "-d", "--wait")
        for n in range(1, len(self._hosts) + 1):
            _iptables(n, "-F", "INPUT")
        asyncio.run(self._wait_for_voters())

    async def _wait_for_voters(self, timeout: float = 60.0) -> None:
        """Until every node has joined as a voter: before that the first node is a quorum
        on its own and a partition changes nothing."""
        deadline = asyncio.get_running_loop().time() + timeout
        seen: object = None
        while asyncio.get_running_loop().time() < deadline:
            try:
                seen = await self.control.cluster_info()
                if sorted(node.address for node in seen if node.role == NodeRole.VOTER) == (
                    sorted(self.addresses)
                ):
                    return
            except Exception as exc:  # no leader yet
                seen = exc
            await asyncio.sleep(0.5)
        raise RuntimeError(f"netfault cluster did not form within {timeout}s; last: {seen!r}")

    def down(self) -> None:
        _compose("down", "-v")

    @contextlib.asynccontextmanager
    async def isolate_from_followers(self, leader_address: str) -> AsyncIterator[None]:
        """Stop the leader from hearing the other nodes, while they still hear it.

        A write the leader accepts meanwhile reaches the followers, but their
        acknowledgements do not come back: the leader steps down and fails the write with
        "leadership lost", then a follower that holds the entry is elected and commits it.
        The client is not a node, so its own connection to the leader keeps working.
        """
        leader = self.addresses.index(leader_address) + 1
        followers = [host for n, host in enumerate(self._hosts, 1) if n != leader]
        try:
            for host in followers:
                rule = ("INPUT", "-p", "tcp", "-s", host, "--dport", str(_PORT), "-j", "DROP")
                await asyncio.to_thread(_iptables, leader, "-A", *rule)
            yield
        finally:
            await asyncio.to_thread(_iptables, leader, "-F", "INPUT")


def _compose(*args: str) -> None:
    _run_docker("compose", "-f", str(_COMPOSE_FILE), *args)


def _iptables(node: int, *args: str) -> None:
    _run_docker("exec", f"dqlite-netfault-fw{node}", "iptables", *args)
