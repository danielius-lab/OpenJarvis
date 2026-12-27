"""Read a Google calendar through its secret iCal link.

The link is copied from Google Calendar's own settings, so nobody has to set
up a Google project just to let Jarvis see a calendar. It can only read.
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Dict, List, NamedTuple, Optional, Tuple, Union
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

_MAX_BYTES = 20_000_000
_KEEP_SECONDS = 120
_FREQUENCIES = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")

# Reading a long calendar takes seconds, so a copy is kept for two minutes.
_kept: Dict[str, Tuple[float, str]] = {}


class Event(NamedTuple):
    """One meeting or all-day entry. All-day entries have plain dates."""

    title: str
    place: str
    start: Union[datetime, date]
    end: Union[datetime, date]


def check_link(link: str) -> str:
    """Return the tidy link, or raise ``ValueError`` saying what is wrong."""
    link = link.strip().strip("<>\"'")
    parts = urlsplit(link)
    if parts.scheme != "https" or parts.hostname != "calendar.google.com":
        raise ValueError(
            "This is not the right link. It must start with https://calendar.google.com"
        )
    if not re.fullmatch(r"/calendar/ical/[^/]+/[^/]+/basic\.ics", parts.path):
        raise ValueError(
            "This is a different Google link. Copy the one under "
            '"Secret address in iCal format". It ends with basic.ics.'
        )
    if "/public/" in parts.path:
        raise ValueError(
            "This is the public address. Copy the one below it, called "
            '"Secret address in iCal format".'
        )
    return f"https://calendar.google.com{parts.path}"


def download(link: str) -> str:
    """The calendar behind *link* as text."""
    link = check_link(link)
    kept = _kept.get(link)
    if kept and time.monotonic() - kept[0] < _KEEP_SECONDS:
        return kept[1]
    data = bytearray()
    with httpx.stream("GET", link, timeout=8.0) as resp:
        resp.raise_for_status()
        for chunk in resp.iter_bytes():
            data += chunk
            if len(data) > _MAX_BYTES:
                raise ValueError("This calendar is too big to read.")
    text = data.decode("utf-8", "replace")
    if "BEGIN:VCALENDAR" not in text[:200]:
        raise ValueError("Google did not send a calendar for this link.")
    _kept.clear()
    _kept[link] = (time.monotonic(), text)
    return text


# A line such as DTSTART;TZID=Europe/Oslo:20261228T090000
_Line = Tuple[Dict[str, str], str]


def _entries(text: str) -> List[Dict[str, List[_Line]]]:
    """Every VEVENT as property name -> its lines. Alarms inside are skipped."""
    found: List[Dict[str, List[_Line]]] = []
    current: Optional[Dict[str, List[_Line]]] = None
    inside = 0
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        if line == "BEGIN:VEVENT":
            current, inside = {}, 0
        elif line == "END:VEVENT" and current is not None:
            found.append(current)
            current = None
        elif current is None:
            continue
        elif line.startswith("BEGIN:"):
            inside += 1
        elif line.startswith("END:"):
            inside -= 1
        elif not inside:
            match = re.match(r'([\w-]+)((?:;[\w-]+=(?:"[^"]*"|[^;:"]*))*):(.*)', line)
            if match:
                pairs = re.findall(r';([\w-]+)=(?:"([^"]*)"|([^;:"]*))', match[2])
                options = {name.upper(): a or b for name, a, b in pairs}
                current.setdefault(match[1].upper(), []).append((options, match[3]))
    return found


def _moment(value: str, options: Dict[str, str], zone: tzinfo):
    """A date, or a datetime in *zone*, from one iCal value."""
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d").date()
    if value.endswith("Z"):
        parsed = datetime.strptime(value, "%Y%m%dT%H%M%SZ")
        return parsed.replace(tzinfo=timezone.utc)
    try:
        own: tzinfo = ZoneInfo(options["TZID"])
    except (KeyError, ValueError, OSError):
        own = zone
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=own)


def _length(value: str) -> timedelta:
    match = re.fullmatch(
        r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?.*)?", value
    )
    weeks, days, hours, minutes = (
        (int(g or 0) for g in match.groups()) if match else [0] * 4
    )
    return timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes)


def _text(entry: Dict[str, List[_Line]], name: str) -> str:
    raw = entry.get(name, [({}, "")])[0][1]
    return re.sub(r"\\(.)", lambda m: " " if m[1] in "nN" else m[1], raw).strip()


def _repeats(rule: str, start: datetime, low: datetime, high: datetime):
    """Start times of a repeating entry, all as wall-clock times without zone."""
    from dateutil.rrule import rrulestr

    frequency = re.search(r"FREQ=(\w+)", rule)
    if not frequency or frequency[1] not in _FREQUENCIES:
        return [start]
    return rrulestr(rule, dtstart=start).between(low, high, inc=True)


def upcoming(text: str, start: datetime, end: datetime) -> List[Event]:
    """Entries between *start* and *end*, in the time zone of *start*."""
    zone = start.tzinfo or timezone.utc
    entries = _entries(text)
    # One changed meeting of a series replaces the one the series would give.
    changed = set()
    for entry in entries:
        for options, value in entry.get("RECURRENCE-ID", []):
            changed.add((_text(entry, "UID"), _key(_moment(value, options, zone))))
    events = []
    for entry in entries:
        try:
            events += _read(entry, changed, start, end, zone)
        except (KeyError, ValueError, OverflowError):
            continue  # One broken entry must not hide the rest.
    return sorted(events, key=lambda e: _wall(e.start, zone))


def _key(moment: Union[datetime, date]) -> str:
    if isinstance(moment, datetime):
        return moment.astimezone(timezone.utc).isoformat()
    return moment.isoformat()


def _wall(moment: Union[datetime, date], zone: tzinfo) -> datetime:
    if isinstance(moment, datetime):
        return moment.astimezone(zone).replace(tzinfo=None)
    return datetime(moment.year, moment.month, moment.day)


def _read(entry, changed, start: datetime, end: datetime, zone: tzinfo) -> List[Event]:
    if _text(entry, "STATUS").upper() == "CANCELLED":
        return []
    options, value = entry["DTSTART"][0]
    first = _moment(value, options, zone)
    all_day = not isinstance(first, datetime)
    if "DTEND" in entry:
        length = _moment(entry["DTEND"][0][1], entry["DTEND"][0][0], zone) - first
    elif "DURATION" in entry:
        length = _length(entry["DURATION"][0][1])
    else:
        length = timedelta(days=1 if all_day else 0)

    # Repeat in the entry's own clock time, so 9:00 stays 9:00 in summer.
    own = zone if all_day else first.tzinfo
    wall = _wall(first, own)
    low, high = _wall(start, own) - length, _wall(end, own)
    if "RRULE" in entry:
        rule = entry["RRULE"][0][1]
        until = re.search(r"UNTIL=(\w+)", rule)
        if until:
            last = _wall(_moment(until[1], {}, own), own)
            rule = rule.replace(until[0], f"UNTIL={last:%Y%m%dT%H%M%S}")
        times = _repeats(rule, wall, low, high)
    else:
        times = [wall]

    skipped = {
        _key(_moment(one, opts, zone))
        for opts, values in entry.get("EXDATE", [])
        for one in values.split(",")
    }
    uid, is_change = _text(entry, "UID"), "RECURRENCE-ID" in entry
    events = []
    for at in times:
        begin = at.date() if all_day else at.replace(tzinfo=own)
        if _key(begin) in skipped or (not is_change and (uid, _key(begin)) in changed):
            continue
        finish = begin + length
        if _wall(finish, zone) <= _wall(start, zone) or _wall(begin, zone) >= _wall(
            end, zone
        ):
            continue
        if not all_day:
            begin, finish = begin.astimezone(zone), finish.astimezone(zone)
        title = _text(entry, "SUMMARY") or "(no title)"
        events.append(Event(title, _text(entry, "LOCATION"), begin, finish))
    return events
