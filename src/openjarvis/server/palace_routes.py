"""What the Memory page shows: everything Jarvis remembers about the user."""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from openjarvis.memory.palace import MemoryPalace, user_name
from openjarvis.memory.store import TRUST_TRUSTED, Fact

palace_router = APIRouter(prefix="/v1/memory/palace", tags=["memory"])


class Memory(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    label: str = Field("", max_length=32)
    topic: str = Field("", max_length=24)
    quote: str = Field("", max_length=500)
    created_at: float = Field(0.0, ge=0, allow_inf_nan=False)


class Copy(BaseModel):
    memories: list[Memory] = Field(max_length=1000)


def _palace(request: Request) -> MemoryPalace:
    palace = getattr(request.app.state, "memory_service", None)
    if not isinstance(palace, MemoryPalace):
        raise HTTPException(status_code=503, detail="Jarvis's memory is turned off")
    return palace


@palace_router.get("")
def show(request: Request, now: bool = False):
    """All memories. With *now*, what was just said is read right away."""
    palace = _palace(request)
    if now:
        palace.hurry()
    facts = [fact for fact in palace.list_facts() if fact.trusted_for_recall]
    return {
        "name": user_name(facts),
        "pending": palace.pending,
        "problem": palace.problem,
        "memories": [
            {
                "id": fact.id,
                "text": fact.text,
                "label": fact.label or fact.text[:32],
                "topic": fact.topic or "Other",
                "quote": fact.quote,
                "created_at": fact.created_at,
            }
            for fact in facts
        ],
    }


@palace_router.delete("/{memory_id}")
def forget(memory_id: str, request: Request):
    if not _palace(request).forget(memory_id):
        raise HTTPException(status_code=404, detail="He does not remember that")
    return {"status": "forgotten"}


@palace_router.post("")
def restore(copy: Copy, request: Request):
    """Put a saved copy back; what he already knows stays as it is."""
    facts = [
        Fact(
            text=memory.text.strip(),
            source="copy",
            created_at=memory.created_at or time.time(),
            trust=TRUST_TRUSTED,
            label=memory.label,
            topic=memory.topic,
            quote=memory.quote,
        )
        for memory in copy.memories
    ]
    return {"added": _palace(request).restore(facts)}
