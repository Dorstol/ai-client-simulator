from __future__ import annotations

import asyncio
import json
from typing import NoReturn

import pytest
from src.modules.delivery.transport_guard import (
    DRIVER_PROCESS,
    READ_LOOP,
    FramedReader,
    install_transport_guard,
    transport_class,
)

LIMIT = 100
# PipeTransport.connect() normally sets these two private attributes.
STOPPED_FUTURE = "_stopped_future"


class Refused(Exception):
    pass


def refuse() -> NoReturn:
    raise Refused()


def frame(payload: bytes) -> bytes:
    return len(payload).to_bytes(4, byteorder="little") + payload


def feed(data: bytes) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    return reader


class FakeDriverProcess:
    def __init__(self, stdout: asyncio.StreamReader) -> None:
        self.stdout = stdout
        self.stdin = object()

    async def communicate(self) -> tuple[bytes, bytes]:
        return b"", b""


async def test_framed_reader_passes_frames_up_to_the_limit() -> None:
    small, largest = b'{"a":1}', b"x" * LIMIT
    reader = FramedReader(feed(frame(small) + frame(largest)), LIMIT, refuse)

    assert await reader.readexactly(4) == frame(small)[:4]
    assert await reader.readexactly(len(small)) == small
    assert await reader.readexactly(4) == frame(largest)[:4]
    assert await reader.readexactly(60) + await reader.readexactly(40) == largest
    assert await reader.read() == b""


async def test_framed_reader_aborts_before_reading_an_oversized_payload() -> None:
    payload = b"y" * (LIMIT + 1)
    source = feed(frame(payload))
    reader = FramedReader(source, LIMIT, refuse)

    with pytest.raises(Refused):
        await reader.readexactly(4)

    assert await source.read() == payload


async def test_guard_runs_inside_playwrights_own_read_loop() -> None:
    # Breaks loudly if an upgrade changes how PipeTransport frames driver messages.
    probe = type("Probe", (transport_class(),), {})
    install_transport_guard(LIMIT, refuse, transport=probe)
    transport = probe(asyncio.get_running_loop())
    received: list[object] = []
    transport.on_message = received.append
    setattr(transport, STOPPED_FUTURE, asyncio.get_running_loop().create_future())
    stdout = feed(frame(json.dumps({"a": 1}).encode()) + frame(b"z" * (LIMIT + 1)))
    setattr(transport, DRIVER_PROCESS, FakeDriverProcess(stdout))

    with pytest.raises(Refused):
        await getattr(transport, READ_LOOP)()

    assert received == [{"a": 1}]


async def test_guard_turns_memory_exhaustion_in_the_read_loop_into_an_abort() -> None:
    probe = type("Probe", (transport_class(),), {})
    install_transport_guard(LIMIT, refuse, transport=probe)
    transport = probe(asyncio.get_running_loop())

    def exhausted(message: object) -> None:
        raise MemoryError()

    transport.on_message = exhausted
    setattr(transport, STOPPED_FUTURE, asyncio.get_running_loop().create_future())
    setattr(transport, DRIVER_PROCESS, FakeDriverProcess(feed(frame(b'{"a":1}'))))

    with pytest.raises(Refused):
        await getattr(transport, READ_LOOP)()


def test_installed_playwright_matches_what_the_guard_expects() -> None:
    transport_class()
