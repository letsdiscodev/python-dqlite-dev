"""Shared test utilities for the python-dqlite stack.

This package is NOT pip-installed. Consumer packages reach it via a
``sys.path`` insertion in their ``tests/conftest.py`` that points at
``<workspace>/python-dqlite-dev/testlib``. See the python-dqlite-dev
``testlib/README.md`` for the bootstrap snippet.

Public surface:

- :class:`TestClusterControl` — drives the test cluster
  deterministically (transfer leadership, observe convergence)
  using the admin methods in ``python-dqlite-client``.
- :func:`cluster_control` — pytest fixture wrapping
  :class:`TestClusterControl` against the env-configured cluster.
- :class:`FaultProxy` and the ``fault_proxy`` fixture — lose, cut or
  replace one client's replies, in process.
- :class:`NetfaultCluster` and the ``netfault_cluster`` fixture — a
  second cluster whose nodes can be partitioned (opt-in).
"""

from dqlitetestlib.cluster_control import TestClusterControl
from dqlitetestlib.fixtures import cluster_control, fault_proxy, netfault_cluster
from dqlitetestlib.netfault import NetfaultCluster
from dqlitetestlib.proxy import FaultProxy

__all__ = [
    "FaultProxy",
    "NetfaultCluster",
    "TestClusterControl",
    "cluster_control",
    "fault_proxy",
    "netfault_cluster",
]
