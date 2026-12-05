"""Calendar commands: calendars, events (list/get/create/update/delete), freebusy."""

from __future__ import annotations

from typing import Optional

import click
from googleapiclient.errors import HttpError

from .auth import build_service
from .output import emit, emit_error


def _service():
    return build_service("calendar", "v3")


def _call(fn, *args, **kwargs):
    try:
        return fn.execute()
    except HttpError as e:
        emit_error(f"Calendar API error {e.resp.status}: {e.content.decode('utf-8', 'replace')}")


@click.group()
def calendar():
    """Google Calendar: calendars, events and free/busy."""


@calendar.group("calendars")
def calendars():
    """Manage calendar lists and metadata."""


@calendars.command("list")
def list_calendars():
    """List calendars on the account."""
    svc = _service()
    res = _call(svc.calendarList().list())
    emit({"calendars": [
        {"id": c["id"], "summary": c.get("summary"), "primary": c.get("primary", False),
         "timeZone": c.get("timeZone")}
        for c in res.get("items", [])
    ]})


@calendars.command("get")
@click.argument("calendar_id")
def get_calendar(calendar_id: str):
    """Get a calendar's metadata."""
    svc = _service()
    res = _call(svc.calendars().get(calendarId=calendar_id))
    emit({"id": res["id"], "summary": res.get("summary"), "timeZone": res.get("timeZone"),
          "description": res.get("description")})


@calendar.group("events")
def events():
    """Manage calendar events."""


@events.command("list")
@click.option("--calendar-id", default="primary", show_default=True)
@click.option("--time-min", default=None, help="ISO 8601 start (e.g. 2026-12-01T00:00:00Z).")
@click.option("--time-max", default=None, help="ISO 8601 end.")
@click.option("--max-results", default=25, show_default=True)
def list_events(calendar_id: str, time_min: Optional[str], time_max: Optional[str],
                max_results: int):
    """List events, optionally within a time window."""
    svc = _service()
    req = svc.events().list(calendarId=calendar_id, maxResults=max_results)
    if time_min:
        req = req(timeMin=time_min)
    if time_max:
        req = req(timeMax=time_max)
    res = _call(req)
    emit({"events": [
        {"id": e["id"], "summary": e.get("summary"), "status": e.get("status"),
         "start": e.get("start"), "end": e.get("end"), "location": e.get("location")}
        for e in res.get("items", [])
    ], "nextPageToken": res.get("nextPageToken")})


@events.command("get")
@click.argument("event_id")
@click.option("--calendar-id", default="primary", show_default=True)
def get_event(event_id: str, calendar_id: str):
    """Get a single event's full details."""
    svc = _service()
    res = _call(svc.events().get(calendarId=calendar_id, eventId=event_id))
    emit(res)


@events.command("create")
@click.option("--calendar-id", default="primary", show_default=True)
@click.option("--summary", required=True, help="Event title.")
@click.option("--start", "start_time", required=True, help="ISO 8601 start time.")
@click.option("--end", "end_time", required=True, help="ISO 8601 end time.")
@click.option("--description", default=None)
@click.option("--location", default=None)
@click.option("--attendees", default=None, help="Comma-separated email addresses.")
def create_event(calendar_id: str, summary: str, start_time: str, end_time: str,
                 description: Optional[str], location: Optional[str],
                 attendees: Optional[str]):
    """Create an event."""
    svc = _service()
    body: dict = {
        "summary": summary,
        "start": {"dateTime": start_time},
        "end": {"dateTime": end_time},
    }
    if description:
        body["description"] = description
    if location:
        body["location"] = location
    if attendees:
        body["attendees"] = [{"email": a.strip()} for a in attendees.split(",") if a.strip()]
    res = _call(svc.events().insert(calendarId=calendar_id, body=body))
    emit({"id": res["id"], "htmlLink": res.get("htmlLink"), "start": res.get("start"),
          "end": res.get("end")})


@events.command("update")
@click.argument("event_id")
@click.option("--calendar-id", default="primary", show_default=True)
@click.option("--summary", default=None)
@click.option("--start", "start_time", default=None, help="ISO 8601 start time.")
@click.option("--end", "end_time", default=None, help="ISO 8601 end time.")
@click.option("--description", default=None)
@click.option("--location", default=None)
def update_event(event_id: str, calendar_id: str, summary: Optional[str],
                 start_time: Optional[str], end_time: Optional[str],
                 description: Optional[str], location: Optional[str]):
    """Update fields on an existing event (only provided fields change)."""
    svc = _service()
    body: dict = {}
    if summary is not None:
        body["summary"] = summary
    if start_time is not None:
        body["start"] = {"dateTime": start_time}
    if end_time is not None:
        body["end"] = {"dateTime": end_time}
    if description is not None:
        body["description"] = description
    if location is not None:
        body["location"] = location
    if not body:
        emit_error("Provide at least one field to update.")
    res = _call(svc.events().update(calendarId=calendar_id, eventId=event_id, body=body))
    emit({"id": res["id"], "summary": res.get("summary"), "start": res.get("start"),
          "end": res.get("end")})


@events.command("delete")
@click.argument("event_id")
@click.option("--calendar-id", default="primary", show_default=True)
def delete_event(event_id: str, calendar_id: str):
    """Delete an event."""
    svc = _service()
    _call(svc.events().delete(calendarId=calendar_id, eventId=event_id))
    emit({"deleted": event_id})


@calendar.command("freebusy")
@click.option("--time-min", required=True, help="ISO 8601 start.")
@click.option("--time-max", required=True, help="ISO 8601 end.")
@click.option("--calendar-id", multiple=True, default=("primary",), show_default=True)
def freebusy(time_min: str, time_max: str, calendar_id: tuple[str, ...]):
    """Check free/busy for calendars in a time window."""
    svc = _service()
    body = {"timeMin": time_min, "timeMax": time_max,
            "calendarIds": list(calendar_id)}
    res = _call(svc.freebusy().query(body=body))
    emit({"calendars": res.get("calendars", {})})
