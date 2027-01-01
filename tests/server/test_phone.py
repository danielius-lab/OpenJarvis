"""The code that opens Jarvis on a phone."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server.phone import phone_router


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(phone_router)
    return TestClient(app)


def test_code_for_an_address(client):
    address = "https://my-space-8000.app.github.dev"
    answer = client.get("/v1/phone/code.svg", params={"address": address})
    assert answer.headers["content-type"] == "image/svg+xml"
    assert b"<svg" in answer.content


@pytest.mark.parametrize("address", ["", "javascript:alert(1)", "https://a.dev/x?y"])
def test_only_plain_addresses(client, address):
    answer = client.get("/v1/phone/code.svg", params={"address": address})
    assert answer.status_code == 422
