"""Connect everyday apps to Jarvis from the Settings page (``/v1/apps``)."""

from __future__ import annotations

import asyncio
import html
import logging
import os
import secrets
import time
from datetime import datetime
from typing import Any, Callable, Dict
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from openjarvis.connectors import garmin, live, oauth
from openjarvis.server import claude_plan
from openjarvis.server.cloud_router import has_groq_key
from openjarvis.server.routes import _local_now

logger = logging.getLogger(__name__)

apps_router = APIRouter(prefix="/v1/apps", tags=["apps"])

_GOOGLE_FILES = ("gcalendar", "gmail", "google_tasks")
_GOOGLE_READ = {
    "https://www.googleapis.com/auth/calendar.readonly": "Calendar",
    "https://www.googleapis.com/auth/gmail.readonly": "Gmail",
    "https://www.googleapis.com/auth/tasks.readonly": "Tasks",
}
_CALLBACK = "/v1/apps/google/callback"
_SIGN_IN_SECONDS = 900

# Sign-ins that were started here: state -> (page address, time).
_started: Dict[str, tuple[str, float]] = {}


class ConnectApp(BaseModel):
    """What the Settings page sends to connect an app."""

    email: str = ""
    password: str = ""
    token: str = ""
    location: str = ""
    link: str = ""
    client_id: str = ""
    client_secret: str = ""


def _public_origin(request: Request, claimed: str = "") -> str:
    """Address of this server as the browser sees it.

    In a codespace the server only sees "localhost", so the page says where it
    is. That is believed only for this server's own addresses.
    """
    own = str(request.base_url).rstrip("/")
    name = os.environ.get("CODESPACE_NAME")
    port = urlsplit(own).port or 8000
    domain = os.environ.get(
        "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev"
    )
    codespace = f"https://{name}-{port}.{domain}" if name else ""
    claimed = claimed.rstrip("/")
    if claimed in {own, codespace}:
        return claimed
    parts = urlsplit(claimed)
    if parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1"}:
        return f"http://{parts.netloc}"
    return codespace or own


def _google_provider():
    return oauth.OAUTH_PROVIDERS["google"]


def _status(request: Request, origin: str) -> list[Dict[str, Any]]:
    return [
        {
            "id": "google",
            "connected": live.google_connected(),
            "ready": oauth.get_client_credentials(_google_provider()) is not None,
            "redirect_uri": _public_origin(request, origin) + _CALLBACK,
        },
        {"id": "calendar", "connected": bool(live.calendar_link())},
        {"id": "gmail", "connected": live.gmail_imap().is_connected()},
        {"id": "garmin", "connected": bool(live.garmin_key())},
        {"id": "github", "connected": live.github().is_connected()},
        {"id": "weather", "connected": live.weather_place() is not None},
    ]


@apps_router.get("")
def list_apps(request: Request, origin: str = ""):
    """Which apps can be connected, and which are."""
    return {"apps": _status(request, origin), "groq": has_groq_key()}


@apps_router.get("/claude")
async def claude_status(request: Request):
    """Whether hard questions can use the user's Claude plan, and how much was used."""
    return await claude_plan.status(
        _local_now(getattr(request.app.state, "config", None))
    )


def _connect(app_id: str, body: ConnectApp) -> None:
    if app_id == "google":
        client_id, secret = body.client_id.strip(), body.client_secret.strip()
        if not client_id.endswith(".apps.googleusercontent.com"):
            raise ValueError("The Client ID must end with .apps.googleusercontent.com.")
        if not secret or secret.endswith(".apps.googleusercontent.com"):
            raise ValueError("Please paste the Client secret too.")
        oauth.save_client_credentials(_google_provider(), client_id, secret)
    elif app_id == "calendar":
        live.save_calendar_link(body.link)
    elif app_id == "gmail":
        # Google shows the app password in groups with spaces.
        password = "".join(body.password.split())
        if len(password) != 16:
            raise ValueError(
                "This must be a 16-letter app password, not your normal password."
            )
        live.gmail_imap().connect_with_credentials(body.email, password)
    elif app_id == "github":
        live.github().set_token(body.token)
    elif app_id == "garmin":
        live.save_garmin_key(body.token)
    elif app_id == "weather":
        live.save_weather_place(body.location)
    else:
        raise HTTPException(404, "Unknown app")


def _plain_error(app_id: str, exc: Exception) -> str:
    """An error the user can act on. Never repeats what was typed in."""
    from imaplib import IMAP4

    if isinstance(exc, IMAP4.error):
        return "Gmail refused this email and app password. Check both."
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return f"The key was refused (error {code}). Check that it is right."
    if isinstance(exc, (httpx.HTTPError, OSError)):
        return "The app could not be reached. Try again in a minute."
    if isinstance(exc, (ValueError, RuntimeError)):
        return str(exc)
    return "This did not work. Try again."


@apps_router.post("/{app_id}/connect")
async def connect_app(app_id: str, body: ConnectApp):
    """Check what the user entered and save it only if it works."""
    try:
        await asyncio.to_thread(_connect, app_id, body)
    except HTTPException:
        raise
    except Exception as exc:
        logger.info("Connecting %s failed: %s", app_id, type(exc).__name__)
        raise HTTPException(400, _plain_error(app_id, exc)) from None
    return {"ok": True}


@apps_router.post("/{app_id}/test")
async def try_app(app_id: str):
    """Read from a connected app once, to show that it really works."""
    now = datetime.now().astimezone()
    readers: Dict[str, Callable] = {
        "calendar": live.read_calendar_link,
        "gmail": live.read_imap_mail,
        "github": live.read_github,
        "weather": live.read_weather,
    }

    def google() -> None:
        problems = []
        for name, read in (
            ("Calendar", live.read_calendar),
            ("Gmail", live.read_google_mail),
            ("Tasks", live.read_tasks),
        ):
            try:
                read(now)
            except Exception as exc:
                problems.append(f"{name}: {live.explain(exc)}.")
        if problems:
            raise ValueError(" ".join(problems))

    try:
        if app_id == "garmin":
            key = live.garmin_key()
            return {
                "works": True,
                "seen": await asyncio.to_thread(garmin.newest, key, now),
            }
        if app_id == "google":
            await asyncio.to_thread(google)
        elif app_id in readers:
            await asyncio.to_thread(readers[app_id], now)
        else:
            raise HTTPException(404, "Unknown app")
    except HTTPException:
        raise
    except ValueError as exc:
        return {"works": False, "problem": str(exc)}
    except Exception as exc:
        return {"works": False, "problem": f"It does not work: {live.explain(exc)}."}
    return {"works": True}


@apps_router.delete("/claude")
async def sign_out_of_claude():
    """Sign out, so that the user can sign in with another Claude account."""
    if not await claude_plan.sign_out():
        raise HTTPException(status_code=502, detail="Claude is still signed in.")
    return {"signed_in": False}


@apps_router.delete("/{app_id}")
def disconnect_app(app_id: str):
    """Forget the sign-in of an app."""
    if app_id == "google":
        provider = _google_provider()
        pair, signed_in = (
            oauth.get_client_credentials(provider),
            live.google_connected(),
        )
        for filename in provider.credential_files:
            oauth.delete_tokens(str(oauth._CONNECTORS_DIR / filename))
        # Keep the setup, so signing in again is one click. Pressed once more,
        # without being signed in, the setup goes too.
        if pair and signed_in:
            oauth.save_client_credentials(provider, *pair)
    elif app_id == "calendar":
        oauth.delete_tokens(live.saved_file("calendar_link"))
    elif app_id == "gmail":
        live.gmail_imap().disconnect()
    elif app_id == "github":
        live.github().disconnect()
    elif app_id == "garmin":
        oauth.delete_tokens(live.saved_file("garmin"))
        garmin.forget_token()
    elif app_id == "weather":
        oauth.delete_tokens(live.saved_file("weather_place"))
    else:
        raise HTTPException(404, "Unknown app")
    return {"ok": True}


def _page(title: str, text: str, status: int = 200) -> HTMLResponse:
    close = "<script>setTimeout(()=>window.close(),2500)</script>"
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>Jarvis</title>"
        "<body style='font-family:system-ui;text-align:center;padding:60px;"
        "background:#040a13;color:#f5f7fa'>"
        f"<h2>{html.escape(title)}</h2><p>{html.escape(text)}</p>"
        f"{close if status == 200 else ''}",
        status_code=status,
    )


@apps_router.get("/google/start")
def google_start(request: Request, origin: str = ""):
    """Address of Google's own sign-in page, to open in a new window."""
    pair = oauth.get_client_credentials(_google_provider())
    if pair is None:
        raise HTTPException(400, "Finish the setup steps first.")
    now = time.monotonic()
    for old in [s for s, (_, at) in _started.items() if now - at > _SIGN_IN_SECONDS]:
        _started.pop(old, None)
    state = secrets.token_urlsafe(24)
    redirect = _public_origin(request, origin) + _CALLBACK
    _started[state] = (redirect, now)
    params = {
        "client_id": pair[0],
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": " ".join(_GOOGLE_READ),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return {"url": f"{_google_provider().auth_endpoint}?{urlencode(params)}"}


@apps_router.get("/google/callback")
def google_callback(code: str = "", state: str = "", error: str = ""):
    """Finish the sign-in that Google sends back here."""
    redirect, _ = _started.pop(state, ("", 0.0))
    if not redirect:
        return _page(
            "Please try again", "This sign-in was not started here, or is too old.", 400
        )
    if error or not code:
        return _page("Not connected", "The sign-in was cancelled.", 400)
    provider = _google_provider()
    pair = oauth.get_client_credentials(provider)
    if pair is None:
        return _page("Not set up yet", "Finish the steps in Settings first.", 400)
    try:
        tokens = oauth._exchange_token(provider, code, *pair, redirect)
    except httpx.HTTPStatusError:
        return _page(
            "Google refused the sign-in",
            "The Client ID or Client secret is probably wrong. Enter them again.",
            400,
        )
    except Exception as exc:
        logger.warning("Google sign-in failed: %s", type(exc).__name__)
        return _page("Google could not be reached", "Try again in a minute.", 502)
    granted = str(tokens.get("scope", " ".join(_GOOGLE_READ))).split()
    missing = [name for scope, name in _GOOGLE_READ.items() if scope not in granted]
    if len(missing) == len(_GOOGLE_READ):
        return _page(
            "Nothing was allowed", "Sign in again and tick the boxes for Jarvis.", 400
        )
    for name in _GOOGLE_FILES:
        oauth.save_tokens(
            live.saved_file(name),
            {
                "access_token": tokens["access_token"],
                "refresh_token": tokens.get("refresh_token", ""),
                "client_id": pair[0],
                "client_secret": pair[1],
            },
        )
    if missing:
        return _page(
            "Connected", f"Jarvis may not see: {', '.join(missing)}. That is fine."
        )
    return _page("Connected", "You can close this window and go back to Jarvis.")
