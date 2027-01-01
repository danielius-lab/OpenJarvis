"""The user's own Garmin data, through Garmin's official Personal API.

The user makes a key in Garmin Connect. It is exchanged for a token that works
for a day. Everything here only reads, and no measurements are stored.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx

from openjarvis.connectors import oauth

logger = logging.getLogger(__name__)

_BASE = "https://personal.connectapi.garmin.com"
_TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
# Together shorter than what a question may wait for an app (live._TIMEOUT).
_TIMEOUT = 3.8
_MAX_ACTIVITIES = 5
_MANY_ACTIVITIES = 12  # When the question is about them.

_RENEW_SECONDS = 6 * 3600
_lock = threading.Lock()

_LONG = re.compile(
    r"\b(months?|weeks|trends?|average|usually|lately|30 days|28 days"
    r"|getting (?:better|worse)|improv\w+)\b",
    re.I,
)
# Parts of the day's summary that are only added when they are asked for.
_DETAILS = {
    "calories": re.compile(r"\b(calories?|burn(?:ed|t)?|kcal)\b", re.I),
    "intensityMinutes": re.compile(r"\b(intensity|active minutes)\b", re.I),
    "respiration": re.compile(r"\b(breath\w*|respiration)\b", re.I),
    "pulseOx": re.compile(r"\b(oxygen|pulse ?ox|spo2)\b", re.I),
    "hydration": re.compile(r"\b(water|hydrat\w+|drink|drunk|drank)\b", re.I),
}
_ACTIVITIES = re.compile(
    r"\b(work(?:ed)? ?outs?|practi[cs]es?|activit\w+|train\w*|exercis\w+|gym|sports?"
    r"|runs?|ran|running|walks?|rides?|swims?|games?|match(?:es)?)\b",
    re.I,
)
_SYNC = re.compile(r"\b(sync\w*|synchron\w*|refresh|update\w*)\b", re.I)
_WEIGHT = re.compile(r"\b(weigh\w*|kilos?)\b", re.I)
_FITNESS = re.compile(r"\b(vo2|fitness|how fit|in shape)\b", re.I)


class GarminKeyError(Exception):
    """Garmin no longer accepts the key."""


class GarminSignInError(RuntimeError):
    """Garmin gave no token, although nothing is wrong with the key."""

    def __init__(self, status: int) -> None:
        super().__init__(
            f"Garmin did not let Jarvis sign in just now (error {status}). Your key "
            "is not the problem. Try again later."
        )
        self.status = status


def _ends_at(token: str) -> float:
    """When a token ends; if it does not say, in an hour."""
    try:
        part = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return float(data["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        return time.time() + 3600


def _token_file() -> str:
    return str(oauth._CONNECTORS_DIR / "garmin_token.json")


def _owner(key: str) -> str:
    """Tells whose token it is without writing the key down again."""
    return hashlib.sha256(key.encode()).hexdigest()


def _kept(key: str) -> Tuple[str, float]:
    """The token kept for *key* and when it ends, or ("", 0)."""
    saved = oauth.load_tokens(_token_file()) or {}
    if saved.get("owner") != _owner(key):
        return "", 0.0
    try:
        return str(saved["token"]), float(saved["ends_at"])
    except (KeyError, TypeError, ValueError):
        return "", 0.0


def _exchange(key: str) -> str:
    """Ask Garmin for a new token."""
    for last_try in (False, True):
        resp = httpx.post(
            f"{_BASE}{_TOKEN_PATH}",
            headers={"Authorization": f"ApiKey {key}", "Accept": "*/*"},
            timeout=_TIMEOUT,
        )
        if resp.status_code < 500 or last_try:
            break
        time.sleep(0.5)
    if resp.status_code in (400, 401, 403):
        raise GarminKeyError
    if resp.status_code == 429 or resp.status_code >= 500:
        raise GarminSignInError(resp.status_code)
    resp.raise_for_status()
    return resp.text.strip().strip('"')  # Plain text, not JSON.


def get_token(key: str, fresh: bool = False) -> str:
    """Exchange the user's key for a token, or reuse the last one.

    It is kept on disk, because Jarvis restarts often and Garmin does not always
    hand out a new one to computers in the cloud. For the same reason a new one
    is asked for hours before the old one ends.
    """
    with _lock:
        token, ends_at = ("", 0.0) if fresh else _kept(key)
        left = ends_at - time.time()
        if left > _RENEW_SECONDS:
            return token
        try:
            new = _exchange(key)
        except (GarminSignInError, httpx.TransportError):
            if left > 60:
                return token
            raise
        oauth.save_tokens(
            _token_file(),
            {"owner": _owner(key), "token": new, "ends_at": _ends_at(new)},
        )
        return new


def forget_token() -> None:
    """Drop the kept token."""
    with _lock:
        oauth.delete_tokens(_token_file())


def check_key(key: str) -> str:
    """The cleaned key, if Garmin accepts it."""
    key = "".join(key.split())
    if not key or not key.isascii():
        raise ValueError("Please paste the key from Garmin.")
    try:
        get_token(key, fresh=True)
    except GarminKeyError:
        raise ValueError(
            "Garmin refused this key. Copy it again, or make a new one."
        ) from None
    return key


def _get(key: str, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
    """Read one thing from Garmin; None when there is nothing."""

    def ask(token: str) -> httpx.Response:
        return httpx.get(
            f"{_BASE}{path}",
            params=params,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=_TIMEOUT,
        )

    resp = ask(get_token(key))
    if resp.status_code == 401:
        resp = ask(get_token(key, fresh=True))
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json() if resp.content else None


# ---------------------------------------------------------------------------
# Turning Garmin's answers into short lines
# ---------------------------------------------------------------------------


def _at(data: Any, path: str) -> Any:
    for name in path.split("."):
        data = data.get(name) if isinstance(data, dict) else None
    return data


def _number(data: Any, *paths: str) -> Optional[float]:
    """The first of *paths* with a usable number. Garmin uses -1 for unknown."""
    for path in paths:
        value = _at(data, path)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if value >= 0:
                return value
    return None


def _items(data: Any, *names: str) -> List[Dict[str, Any]]:
    for name in names:
        if isinstance(data, dict):
            data = data.get(name)
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _span(seconds: float) -> str:
    minutes = round(seconds / 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _clock(stamp: Any) -> str:
    """Time of day of one of Garmin's "local" stamps, which are already shifted."""
    if isinstance(stamp, (int, float)):
        return f"{datetime.fromtimestamp(stamp / 1000, timezone.utc):%H:%M}"
    if isinstance(stamp, str):
        try:
            return f"{datetime.fromisoformat(stamp):%H:%M}"
        except ValueError:
            pass
    return ""


def _day(item: Dict[str, Any]) -> str:
    return str(item.get("calendarDate") or "")[:10]


def _day_name(day: str, today: date) -> str:
    when = date.fromisoformat(day)
    near = {0: " (today)", 1: " (yesterday)"}.get((today - when).days, "")
    return f"{when:%A %d %B}{near}"


def _words(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower()


def _flat(data: Any, name: str) -> Iterable[str]:
    """Every number inside *data*, named by where it stands."""
    if isinstance(data, dict):
        for key, value in data.items():
            yield from _flat(value, f"{name} {_words(key)}")
    elif isinstance(data, (int, float)) and not isinstance(data, bool) and data >= 0:
        yield f"{name}: {data:g}"


def _mean(values: Iterable[Optional[float]]) -> Optional[float]:
    known = [v for v in values if v is not None]
    return mean(known) if known else None


def _steps(day: Dict[str, Any]) -> Optional[float]:
    return _number(day, "movement.steps.value", "movement.totalSteps", "totalSteps")


def _resting(day: Dict[str, Any]) -> Optional[float]:
    return _number(day, "heartRate.restingValue", "restingHeartRate")


def _score(night: Dict[str, Any]) -> Optional[float]:
    return _number(night, "sleepScores.overall.value")


def _day_line(day: Dict[str, Any], today: date, question: str) -> str:
    parts = []

    def add(text: str, *paths: str) -> None:
        value = _number(day, *paths)
        if value is not None:
            parts.append(text.format(round(value)))

    steps = _steps(day)
    if steps is not None:
        goal = _number(day, "movement.steps.goal", "stepGoal")
        parts.append(f"{steps:.0f} steps" + (f" (goal {goal:.0f})" if goal else ""))
    add("resting heart rate {}", "heartRate.restingValue", "restingHeartRate")
    low = _number(day, "heartRate.minValue", "minHeartRate")
    high = _number(day, "heartRate.maxValue", "maxHeartRate")
    if low and high:
        parts.append(f"heart rate {low:.0f} to {high:.0f}")
    add("stress {} of 100", "stress.avgLevel", "averageStressLevel")
    battery = [
        f"{word} {value:.0f}"
        for word, name in (
            ("latest", "latestValue"),
            ("lowest", "minValue"),
            ("highest", "maxValue"),
        )
        if (value := _number(day, f"bodyBattery.{name}")) is not None
    ]
    if battery:
        parts.append("body battery " + ", ".join(battery))
    for name, asked in _DETAILS.items():
        if asked.search(question):
            parts.extend(list(_flat(day.get(name), _words(name)))[:6])
    return f"{_day_name(_day(day), today)}: {'; '.join(parts)}" if parts else ""


def _night_line(night: Dict[str, Any], hrv: Optional[float], today: date) -> str:
    asleep = _number(night, "sleepTimeSeconds")
    if not asleep:
        return ""
    parts = [f"slept {_span(asleep)}"]
    start = _clock(night.get("sleepStartTimestampLocal"))
    end = _clock(night.get("sleepEndTimestampLocal"))
    if start and end:
        parts[0] += f", {start} to {end}"
    score = _score(night)
    if score is not None:
        parts.append(f"score {score:.0f} of 100")
    for word in ("deep", "rem", "awake"):
        seconds = _number(night, f"{word}SleepSeconds")
        if seconds is not None:
            parts.append(f"{word.replace('rem', 'REM')} {_span(seconds)}")
    if hrv is not None:
        parts.append(f"HRV {hrv:.0f} ms")
    return f"Night before {_day_name(_day(night), today)}: {'; '.join(parts)}"


def _activity_line(activity: Dict[str, Any]) -> str:
    try:
        when = datetime.fromisoformat(str(activity["startTimeLocal"]))
    except (KeyError, ValueError):
        return ""
    kind = str(_at(activity, "activityType.typeKey") or "activity").replace("_", " ")
    name = " ".join(str(activity.get("activityName") or "").split())[:60]
    if name and name.casefold() != kind.casefold():
        kind += f' called "{name}"'
    parts = []
    if distance := _number(activity, "distance"):
        parts.append(f"{distance / 1000:.1f} km")
    if duration := _number(activity, "duration"):
        parts.append(_span(duration))
    if heart := _number(activity, "averageHR"):
        parts.append(f"average heart rate {heart:.0f}")
    if top := _number(activity, "maxHR"):
        parts.append(f"highest {top:.0f}")
    if effect := _number(activity, "aerobicTrainingEffect"):
        parts.append(f"aerobic training effect {effect:.1f} of 5")
    if calories := _number(activity, "calories"):
        parts.append(f"{calories:.0f} calories")
    return f"{when:%A %d %B, %H:%M}: {kind}; {', '.join(parts)}"


def _averages(days: List[Dict], nights: List[Dict], hrv: Dict[str, float]) -> str:
    """Averages, because language models are bad at adding up."""
    parts = []
    if (steps := _mean(map(_steps, days))) is not None:
        parts.append(f"{steps:.0f} steps")
    if (resting := _mean(map(_resting, days))) is not None:
        parts.append(f"resting heart rate {resting:.0f}")
    asleep = [_number(n, "sleepTimeSeconds") or None for n in nights]
    if (sleep := _mean(asleep)) is not None:
        parts.append(f"{_span(sleep)} of sleep")
    if (score := _mean(map(_score, nights))) is not None:
        parts.append(f"sleep score {score:.0f}")
    if hrv:
        parts.append(f"HRV {mean(hrv.values()):.0f} ms")
    return ", ".join(parts)


def read(key: str, now: datetime, question: str = "") -> List[str]:
    """The last week from the watch, newest first, as lines for the prompt."""
    today = now.date()
    length = 28 if _LONG.search(question) else 7
    first = (today - timedelta(days=length - 1)).isoformat()
    last = today.isoformat()
    span = {"startDate": first, "endDate": last}
    month = (today - timedelta(days=27)).isoformat()
    about_activities = bool(_ACTIVITIES.search(question))
    many = _MANY_ACTIVITIES if about_activities else _MAX_ACTIVITIES
    wanted: Dict[str, Tuple[str, Optional[Dict[str, Any]]]] = {
        "days": ("/usersummary-service/v2/dailysummaries", span),
        "nights": ("/sleep-service/sleep/dailySleepSummariesByDate", span),
        "hrv": (f"/hrv-service/hrv/daily/{first}/{last}", None),
        "activities": (
            "/activitylist-service/activities/search/activities",
            {"start": 0, "limit": many},
        ),
    }
    if _WEIGHT.search(question):
        wanted["weight"] = (
            f"/weight-service/weight/range/{month}/{last}",
            {"includeAll": "true"},
        )
    if _FITNESS.search(question):
        wanted["vo2"] = (f"/metrics-service/metrics/maxmet/daily/{month}/{last}", None)
        wanted["age"] = (f"/fitnessage-service/fitnessage/v2/{last}", None)

    get_token(key)  # Once, and not in each of the requests below.
    got: Dict[str, Any] = {}
    failed: Dict[str, Exception] = {}
    with ThreadPoolExecutor(len(wanted)) as pool:
        running = {n: pool.submit(_get, key, *what) for n, what in wanted.items()}
        for name, future in running.items():
            try:
                got[name] = future.result()
            except (httpx.HTTPError, ValueError) as exc:
                failed[name] = exc
                # Without the address: it holds dates, and errors can hold more.
                status = getattr(getattr(exc, "response", None), "status_code", "")
                logger.warning(
                    "Garmin %s failed: %s %s", name, type(exc).__name__, status
                )
    if not got:
        raise next(iter(failed.values()))

    def by_day(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return sorted((i for i in items if _day(i)), key=_day, reverse=True)

    days = by_day(_items(got.get("days"), "data"))
    nights = by_day(_items(got.get("nights")))
    hrv = {
        _day(item): value
        for item in by_day(_items(got.get("hrv"), "hrvSummaries"))
        if (value := _number(item, "lastNightAvg")) is not None
    }

    done = [
        f"Activity on {line}"
        for activity in _items(got.get("activities"))[:many]
        if (line := _activity_line(activity))
    ]
    lines = []
    if average := _averages(days, nights, hrv):
        lines.append(f"Average of the last {length} days: {average}")
    lines += [_day_line(day, today, question) for day in days[:7]]
    lines += [_night_line(night, hrv.get(_day(night)), today) for night in nights[:7]]
    lines += _more(got)
    # First what was asked about: a long text is cut at the end.
    lines = done + lines if about_activities else lines + done
    lines = [line for line in lines if line]
    if not lines and not failed:
        return ["No data in the last days. The watch may not have synced yet."]
    if not any(_day(d) == last and _steps(d) is not None for d in days):
        lines.insert(0, "Nothing from today yet; the watch may not have synced.")
    if _SYNC.search(question):
        lines.insert(
            0,
            "You read Garmin just now, so this is the newest there is. Only the "
            "Garmin Connect app on the phone can sync the watch itself.",
        )
    names = {"days": "daily numbers", "nights": "sleep", "hrv": "HRV", "age": "fitness"}
    lines += [f"The {names.get(n, n)} could not be read just now." for n in failed]
    return lines


def newest(key: str, now: datetime) -> str:
    """What a test shows: the newest day and night that really came through."""
    lines = read(key, now)
    shown = [
        next((line for line in lines if re.match(start, line)), "")
        for start in (r"\w+day \d", r"Night before", r"Activity on")
    ]
    shown += [line for line in lines if line.endswith("could not be read just now.")]
    found = " ".join(f"{line.rstrip('.')}." for line in shown if line)
    if not any(shown[:3]):
        raise ValueError(
            f"Garmin let Jarvis in, but sent no data. {found}"
            "Open Garmin Connect on your phone, sync the watch, then test again."
        )
    return found


def last_night(key: str, now: datetime) -> Optional[float]:
    """Seconds slept last night, or None while the watch has not synced it."""
    today = now.date().isoformat()
    got = _get(
        key,
        "/sleep-service/sleep/dailySleepSummariesByDate",
        {"startDate": today, "endDate": today},
    )
    for night in _items(got):
        if _day(night) == today:
            return _number(night, "sleepTimeSeconds") or None
    return None


def _more(got: Dict[str, Any]) -> List[str]:
    """Weight and fitness, if they were asked for."""
    lines = []
    for item in _items(got.get("weight"), "dailyWeightSummaries")[:5]:
        grams = _number(item, "latestWeight.weight", "weight")
        if grams:
            lines.append(
                f"Weight on {item.get('summaryDate', '')}: {grams / 1000:.1f} kg"
            )
    levels = [
        (str(_at(item, "generic.calendarDate") or ""), value)
        for item in _items(got.get("vo2"))
        if (value := _number(item, "generic.vo2MaxPreciseValue"))
    ]
    if levels:
        day, value = max(levels)
        lines.append(f"VO2 max on {day}: {value:.1f}")
    if age := _number(got.get("age"), "fitnessAge"):
        lines.append(f"Fitness age: {age:.0f}")
    return lines
