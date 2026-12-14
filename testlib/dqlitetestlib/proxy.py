"""An in-process TCP relay that makes one client's replies go wrong.

Give ``FaultProxy.dial`` as ``dial_func`` to a client, pool or DB-API connection; every
connection it opens then runs through a loopback relay. Requests are always forwarded, so
the server executes them. What happens to the replies is set on the proxy before the
request under test is sent.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
from dataclasses import dataclass, field

from dqlitewire.messages.responses import FailureResponse

__all__ = ["FaultProxy"]

_HEADER_SIZE = 8
_WORD_SIZE = 8


@dataclass
class _Session:
    loop: asyncio.AbstractEventLoop
    writers: list[asyncio.StreamWriter]
    tasks: list[asyncio.Task[None]] = field(default_factory=list)


class FaultProxy:
    def __init__(self) -> None:
        self.drop_replies = False
        """While true, nothing the server sends reaches the client: its read times out."""
        self.dropped_bytes = 0
        self._next_reply: tuple[str, int, bytes] | None = None
        self._sessions: list[_Session] = []

    def reset_on_next_reply(self) -> None:
        """When the server next replies, reset the client's connection instead."""
        self._next_reply = ("reset", 0, b"")

    def truncate_next_reply(self, size: int) -> None:
        """Deliver only the first ``size`` bytes of the next reply, then end the stream."""
        self._next_reply = ("truncate", size, b"")

    def fail_next_reply(self, code: int, message: str) -> None:
        """Replace the next reply, whatever it is, with a failure response."""
        self._next_reply = ("replace", 0, FailureResponse(code=code, message=message).encode())

    async def dial(self, address: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        host, _, port = address.rpartition(":")
        up_reader, up_writer = await asyncio.open_connection(host.strip("[]"), int(port))
        session = _Session(asyncio.get_running_loop(), [up_writer])
        accepted = asyncio.Event()

        def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            session.writers.append(writer)
            session.tasks += [
                asyncio.ensure_future(self._forward_requests(reader, up_writer)),
                asyncio.ensure_future(self._forward_replies(up_reader, writer)),
            ]
            accepted.set()

        server = await asyncio.start_server(accept, "127.0.0.1", 0)
        try:
            relay_port = server.sockets[0].getsockname()[1]
            streams = await asyncio.open_connection("127.0.0.1", relay_port)
            await accepted.wait()
        finally:
            server.close()
        self._sessions.append(session)
        return streams

    def close_sessions(self) -> None:
        """Close every connection made through the proxy, on both sides. Thread-safe."""
        for session in self._sessions:
            with contextlib.suppress(RuntimeError):  # the session's loop is already closed
                session.loop.call_soon_threadsafe(_close, session)
        self._sessions = []

    async def _forward_requests(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()

    async def _forward_replies(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            while data := await reader.read(65536):
                if self.drop_replies:
                    self.dropped_bytes += len(data)
                    continue
                if self._next_reply is None:
                    writer.write(data)
                    await writer.drain()
                    continue
                action, size, replacement = self._next_reply
                self._next_reply = None
                if action == "reset":
                    # Linger 0 makes the close send RST instead of FIN.
                    writer.get_extra_info("socket").setsockopt(
                        socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
                    )
                    writer.transport.abort()
                    return
                if action == "truncate":
                    writer.write(data[:size])
                    await writer.drain()
                    return
                await _skip_rest_of_message(reader, data)
                writer.write(replacement)
                await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


async def _skip_rest_of_message(reader: asyncio.StreamReader, start: bytes) -> None:
    """Consume what is left of the message that begins with ``start``."""
    if len(start) < _HEADER_SIZE:
        start += await reader.readexactly(_HEADER_SIZE - len(start))
    (words,) = struct.unpack_from("<I", start)
    missing = _HEADER_SIZE + words * _WORD_SIZE - len(start)
    if missing > 0:
        await reader.readexactly(missing)


def _close(session: _Session) -> None:
    for task in session.tasks:
        task.cancel()
    for writer in session.writers:
        writer.close()
