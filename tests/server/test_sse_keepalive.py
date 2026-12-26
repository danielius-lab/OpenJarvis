"""Tests for SSE keep-alive comments."""

import asyncio

import pytest

from openjarvis.server.sse_keepalive import with_keepalive


def _collect(stream, **kwargs):
    async def run():
        return [item async for item in with_keepalive(stream, **kwargs)]

    return asyncio.run(run())


def test_comments_fill_silence_without_changing_events():
    async def slow():
        yield "data: a\n\n"
        await asyncio.sleep(0.25)
        yield "data: b\n\n"

    items = _collect(slow(), interval=0.1)
    assert items[0] == "data: a\n\n"
    assert items[-1] == "data: b\n\n"
    assert items[1:-1] and set(items[1:-1]) == {": keep-alive\n\n"}


def test_fast_stream_is_untouched():
    async def fast():
        yield "1"
        yield "2"

    assert _collect(fast()) == ["1", "2"]


def test_errors_reach_the_caller():
    async def broken():
        yield "1"
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        _collect(broken())


def test_leaving_early_stops_the_producer():
    closed = []

    async def endless():
        try:
            while True:
                await asyncio.sleep(10)
                yield "never"
        finally:
            closed.append(True)

    async def run():
        stream = with_keepalive(endless(), interval=0.01)
        assert await anext(stream) == ": keep-alive\n\n"
        await stream.aclose()

    asyncio.run(run())
    assert closed == [True]
