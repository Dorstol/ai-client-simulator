"""Refuses oversized Playwright driver messages before the client reads them.

Playwright's Python client reads each driver message whole: a 4-byte little-endian length,
then the payload, gathered in 32 KiB chunks by concatenation, then parsed as JSON. A page can
make the driver send tens of MB at once, which costs GBs while it is read. The guard checks the
length prefix and aborts before any payload byte is read.

This wraps a private Playwright API (`playwright._impl._transport.PipeTransport.run`). The
adapter feature-detects it and refuses to install, and the unit tests run Playwright's own read
loop through it, so an upgrade that changes the internals fails loudly instead of silently.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
from collections.abc import Callable
from typing import NoReturn

from beartype import beartype

TRANSPORT_MODULE = "playwright._impl._transport"
TRANSPORT_CLASS = "PipeTransport"
LENGTH_PREFIX_BYTES = 4
# Statements of PipeTransport.run the guard relies on.
EXPECTED_READ_LOOP = (
    "self._proc.stdout.readexactly(4)",
    'int.from_bytes(buffer, byteorder="little", signed=False)',
    "await self._proc.communicate()",
)
GUARD_MARKER = "__delivery_transport_guard__"
# Private attributes the guard reads and replaces.
READ_LOOP = "run"
DRIVER_PROCESS = "_proc"
DRIVER_STDOUT = "stdout"

Abort = Callable[[], NoReturn]


class TransportGuardUnavailable(Exception):
    pass


@beartype
class FramedReader:
    """Stands in for the driver's stdout stream and tracks message boundaries."""

    def __init__(self, reader: asyncio.StreamReader, max_message_bytes: int, abort: Abort) -> None:
        self._reader = reader
        self._max_message_bytes = max_message_bytes
        self._abort = abort
        self._remaining = 0

    async def readexactly(self, n: int) -> bytes:
        if self._remaining == 0:
            if n != LENGTH_PREFIX_BYTES:
                raise TransportGuardUnavailable("the driver framing is not a length prefix")
            prefix = await self._reader.readexactly(n)
            length = int.from_bytes(prefix, byteorder="little", signed=False)
            if length > self._max_message_bytes:
                self._abort()
            self._remaining = length
            return prefix
        if n > self._remaining:
            raise TransportGuardUnavailable("the driver read past a message boundary")
        data = await self._reader.readexactly(n)
        self._remaining -= n
        return data

    async def read(self, n: int = -1) -> bytes:
        return await self._reader.read(n)


@beartype
def transport_class() -> type:
    """Return Playwright's pipe transport after checking the read loop the guard relies on."""
    try:
        module = importlib.import_module(TRANSPORT_MODULE)
    except ImportError as error:
        raise TransportGuardUnavailable(f"{TRANSPORT_MODULE} is gone") from error
    transport = getattr(module, TRANSPORT_CLASS, None)
    run = getattr(transport, READ_LOOP, None)
    if not isinstance(transport, type) or not inspect.iscoroutinefunction(run):
        raise TransportGuardUnavailable(f"{TRANSPORT_CLASS}.run is gone")
    try:
        source = inspect.getsource(run)
    except (OSError, TypeError) as error:
        raise TransportGuardUnavailable("the read loop source is unavailable") from error
    missing = [statement for statement in EXPECTED_READ_LOOP if statement not in source]
    if missing:
        raise TransportGuardUnavailable(f"the read loop changed: {missing}")
    return transport


@beartype
def install_transport_guard(
    max_message_bytes: int, abort: Abort, *, transport: type | None = None
) -> None:
    """Wrap the transport's read loop. abort runs instead of reading an oversized message, and
    when the loop runs out of memory; it must not return."""
    target = transport if transport is not None else transport_class()
    original = getattr(target, READ_LOOP)
    if getattr(original, GUARD_MARKER, False):
        return

    async def guarded_run(self: object) -> None:
        process = getattr(self, DRIVER_PROCESS, None)
        stdout = getattr(process, DRIVER_STDOUT, None)
        if not isinstance(stdout, asyncio.StreamReader):
            raise TransportGuardUnavailable("the driver process has no stdout stream")
        setattr(process, DRIVER_STDOUT, FramedReader(stdout, max_message_bytes, abort))
        try:
            await original(self)
        except MemoryError:
            abort()

    setattr(guarded_run, GUARD_MARKER, True)
    setattr(target, READ_LOOP, guarded_run)
