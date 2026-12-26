"""Keep quiet SSE streams open while a slow model is still working."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import AsyncGenerator, AsyncIterator

# Hosted proxies such as GitHub Codespaces drop a connection that stays silent
# for about 100 seconds, which a model on a small CPU can easily exceed.
KEEPALIVE_SECONDS = 15.0


async def with_keepalive(
    stream: AsyncIterator[str], *, interval: float = KEEPALIVE_SECONDS
) -> AsyncGenerator[str, None]:
    """Yield from *stream*, adding an SSE comment whenever it goes quiet.

    Clients ignore comment lines, so the events themselves are unchanged.
    """
    pending: asyncio.Future | None = None
    try:
        while True:
            pending = asyncio.ensure_future(anext(stream))
            while not (await asyncio.wait({pending}, timeout=interval))[0]:
                yield ": keep-alive\n\n"
            try:
                item = pending.result()
            except StopAsyncIteration:
                return
            yield item
    finally:
        # The client left early: stop the producer instead of leaking it.
        if pending is not None and not pending.done():
            pending.cancel()
            with suppress(asyncio.CancelledError, StopAsyncIteration):
                await pending
        close = getattr(stream, "aclose", None)
        if close is not None:
            await close()


__all__ = ["KEEPALIVE_SECONDS", "with_keepalive"]
