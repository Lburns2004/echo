#!/usr/bin/env python3
"""Fetch a public iCloud ICS feed and publish a minimal upcoming-events JSON file.

The actual iCloud subscription URL is read from the ICLOUD_CALENDAR_URL environment
variable (GitHub Actions secret). It is never written into the repository.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from icalendar import Calendar
import recurring_ical_events

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "events.json"
LOCAL_TZ = ZoneInfo("Europe/London")
DAYS_AHEAD = 30


def serialise(value):
    if isinstance(value, datetime):
        # Floating local events are interpreted in the calendar's UK display zone.
        if value.tzinfo is None:
            value = value.replace(tzinfo=LOCAL_TZ)
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"Unsupported calendar date type: {type(value).__name__}")


def event_date(component, property_name):
    prop = component.get(property_name)
    if prop is None:
        return None
    return prop.dt


def get_location(component):
    value = component.get("LOCATION")
    if value is None:
        return ""
    # Keep only the location field: do not export descriptions, attendees or links.
    return str(value).strip()


def main():
    raw_url = os.environ.get("ICLOUD_CALENDAR_URL", "").strip()
    if not raw_url:
        raise RuntimeError(
            "Missing ICLOUD_CALENDAR_URL. Add the webcal URL as a GitHub Actions secret."
        )

    if raw_url.startswith("webcal://"):
        feed_url = "https://" + raw_url[len("webcal://"):]
    elif raw_url.startswith("https://"):
        feed_url = raw_url
    else:
        raise RuntimeError("The iCloud calendar URL must start with webcal:// or https://")

    request = Request(
        feed_url,
        headers={
            "User-Agent": "Echo-WSP-Calendar-Sync/1.0",
            "Accept": "text/calendar, text/plain;q=0.9, */*;q=0.8",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            if response.status != 200:
                raise RuntimeError(f"iCloud returned HTTP {response.status}")
            ics_bytes = response.read(10 * 1024 * 1024 + 1)
    except HTTPError as exc:
        raise RuntimeError(f"iCloud returned HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach iCloud calendar feed: {exc.reason}") from exc

    if len(ics_bytes) > 10 * 1024 * 1024:
        raise RuntimeError("The calendar feed is unexpectedly large (over 10 MB).")

    calendar = Calendar.from_ical(ics_bytes)
    if calendar.name != "VCALENDAR":
        raise RuntimeError("The iCloud URL did not return a valid iCalendar feed.")

    now = datetime.now(LOCAL_TZ)
    window_start = datetime.combine(now.date(), time.min, tzinfo=LOCAL_TZ)
    window_end = now + timedelta(days=DAYS_AHEAD)

    # Expand recurring meetings into individual occurrences and honour EXDATE/RDATE.
    occurrences = recurring_ical_events.of(calendar).between(window_start, window_end)

    events = []
    seen = set()
    for component in occurrences:
        if component.name != "VEVENT":
            continue
        start = event_date(component, "DTSTART")
        if start is None:
            continue
        end = event_date(component, "DTEND")
        if end is None:
            duration = component.get("DURATION")
            if duration is not None:
                end = start + duration.dt
            else:
                end = start

        all_day = isinstance(start, date) and not isinstance(start, datetime)
        start_value = serialise(start)
        end_value = serialise(end)
        title = str(component.get("SUMMARY", "(No title)")).strip() or "(No title)"
        location = get_location(component)

        # A stable per-occurrence key prevents duplicate instances in the JSON file.
        uid = str(component.get("UID", ""))
        key = (uid, start_value, end_value)
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "title": title,
            "start": start_value,
            "end": end_value,
            "allDay": all_day,
            "location": location,
        })

    events.sort(key=lambda item: item["start"])
    payload = {
        "updatedAt": now.isoformat(),
        "source": "WSP Calendar",
        "rangeDays": DAYS_AHEAD,
        "events": events,
    }

    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(events)} calendar event(s) to {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # Fail the workflow visibly; keep the last good events.json.
        print(f"Calendar sync failed: {exc}", file=sys.stderr)
        raise
