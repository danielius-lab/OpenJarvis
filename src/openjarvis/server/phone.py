"""A code to scan, so that nobody has to type Jarvis's address on a phone."""

from __future__ import annotations

import io

from fastapi import APIRouter, Query, Response

phone_router = APIRouter(prefix="/v1/phone", tags=["phone"])


@phone_router.get("/code.svg")
def address_code(
    address: str = Query(pattern=r"^https?://[A-Za-z0-9.-]+(:\d+)?$", max_length=200),
) -> Response:
    """Return the address of a page as a QR code."""
    import segno

    picture = io.BytesIO()
    segno.make_qr(address, error="m").save(picture, kind="svg", scale=4, light="#fff")
    return Response(picture.getvalue(), media_type="image/svg+xml")
