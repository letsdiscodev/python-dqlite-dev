"""FaultProxy against a scripted local server: no cluster needed."""

import asyncio
from collections.abc import AsyncIterator

import pytest

from dqlitetestlib import FaultProxy
from dqlitewire.messages.responses import FailureResponse

REPLY = FailureResponse(code=1, message="the real reply").encode()


class Server:
    """Answers every 8-byte request with ``REPLY`` and remembers the requests."""

    def __init__(self) -> None:
        self.requests: list[bytes] = []
        self.address = ""
        self._server: asyncio.Server | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.address = f"127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                self.requests.append(await reader.readexactly(8))
                writer.write(REPLY)
                await writer.drain()
        except (asyncio.IncompleteReadError, OSError):
            writer.close()

    async def stop(self) -> None:
        assert self._server is not None
        self._server.close()


@pytest.fixture
async def server() -> AsyncIterator[Server]:
    server = Server()
    await server.start()
    yield server
    await server.stop()


async def _reply(reader: asyncio.StreamReader, size: int = len(REPLY)) -> bytes:
    return await asyncio.wait_for(reader.readexactly(size), timeout=5)


async def test_passes_requests_and_replies_through(server: Server, fault_proxy: FaultProxy) -> None:
    reader, writer = await fault_proxy.dial(server.address)
    for request in (b"request1", b"request2"):
        writer.write(request)
        assert await _reply(reader) == REPLY
    assert server.requests == [b"request1", b"request2"]


async def test_drop_replies_delivers_the_request_but_no_reply(
    server: Server, fault_proxy: FaultProxy
) -> None:
    reader, writer = await fault_proxy.dial(server.address)
    fault_proxy.drop_replies = True
    writer.write(b"request1")
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(reader.read(1), timeout=0.3)
    assert server.requests == [b"request1"]
    assert fault_proxy.dropped_bytes == len(REPLY)

    fault_proxy.drop_replies = False
    writer.write(b"request2")
    assert await _reply(reader) == REPLY


async def test_reset_on_next_reply(server: Server, fault_proxy: FaultProxy) -> None:
    reader, writer = await fault_proxy.dial(server.address)
    fault_proxy.reset_on_next_reply()
    writer.write(b"request1")
    with pytest.raises(ConnectionResetError):
        await asyncio.wait_for(reader.read(1), timeout=5)
    assert server.requests == [b"request1"]


async def test_truncate_next_reply(server: Server, fault_proxy: FaultProxy) -> None:
    reader, writer = await fault_proxy.dial(server.address)
    fault_proxy.truncate_next_reply(5)
    writer.write(b"request1")
    assert await asyncio.wait_for(reader.read(), timeout=5) == REPLY[:5]
    assert reader.at_eof()
    assert server.requests == [b"request1"]


async def test_fail_next_reply_replaces_one_whole_reply(
    server: Server, fault_proxy: FaultProxy
) -> None:
    reader, writer = await fault_proxy.dial(server.address)
    fault_proxy.fail_next_reply(10506, "leadership lost")
    replacement = FailureResponse(code=10506, message="leadership lost").encode()
    writer.write(b"request1")
    assert await _reply(reader, len(replacement)) == replacement
    writer.write(b"request2")
    assert await _reply(reader) == REPLY
    assert server.requests == [b"request1", b"request2"]


async def test_faults_apply_to_every_connection_dialled(
    server: Server, fault_proxy: FaultProxy
) -> None:
    first = await fault_proxy.dial(server.address)
    second = await fault_proxy.dial(server.address)
    fault_proxy.drop_replies = True
    for reader, writer in (first, second):
        writer.write(b"request1")
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(reader.read(1), timeout=0.3)


async def test_close_sessions_ends_both_sides(server: Server, fault_proxy: FaultProxy) -> None:
    reader, writer = await fault_proxy.dial(server.address)
    writer.write(b"request1")
    assert await _reply(reader) == REPLY
    fault_proxy.close_sessions()
    assert await asyncio.wait_for(reader.read(), timeout=5) == b""


def test_usable_from_a_loop_in_another_thread(fault_proxy: FaultProxy) -> None:
    """The sync DB-API runs its event loop in a thread and sets faults from the caller's."""

    async def scenario() -> bytes:
        server = Server()
        await server.start()
        reader, writer = await fault_proxy.dial(server.address)
        writer.write(b"request1")
        try:
            return await _reply(reader)
        finally:
            await server.stop()

    assert asyncio.run(scenario()) == REPLY
    fault_proxy.close_sessions()  # that loop is closed by now
