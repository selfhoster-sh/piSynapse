"""piSynapse Widget Endpoints
Sidebar weather and calendar widgets.
"""

import logging

from fastapi import APIRouter, HTTPException, Request

import config

logger = logging.getLogger("piSynapse")

router = APIRouter(tags=["widgets"])


@router.get("/widget/weather")
async def widget_weather(request: Request):
    # Same city resolution as the chat tool: the CALLER's DEFAULT_CITY
    # (personal setting wins over the global env default) via
    # effective_setting — the widget must show the city the chat prompt
    # promises, not whatever the global happens to hold.
    try:
        from auth import current_user
        from db import effective_setting

        city = await effective_setting(current_user(request), "DEFAULT_CITY", "")
    except HTTPException:
        raise  # auth failures must not masquerade as "not set"
    except Exception as e:
        logger.warning(f"Weather widget city resolution failed: {e}")
        city = config.DEFAULT_CITY
    if not city:
        return {"ok": False, "error": "DEFAULT_CITY is not set", "city": "", "summary": ""}
    try:
        from weather import _weather_data, format_weather_summary
        data = await _weather_data(city)
        if data is None:
            return {"ok": False, "error": "City not found or forecast unavailable",
                    "city": city, "summary": ""}
        summary = format_weather_summary(data)
        return {"ok": True, "city": data["city"], "temp_c": data["temp_c"],
                "feels_c": data["feels_c"], "condition": data["condition"],
                "wmo_code": data["wmo_code"], "kind": data["kind"], "summary": summary}
    except Exception as e:
        logger.error(f"Weather widget error: {e}")
        return {"ok": False, "error": "Weather service unavailable", "city": city, "summary": ""}


@router.get("/widget/calendar")
async def widget_calendar(request: Request):
    try:
        # The widget reads the CALLER's local calendar store (owner-scoped),
        # so it passes the authenticated user id straight through.
        from auth import current_user
        from local_calendar import list_events_today

        events = await list_events_today(current_user(request))
        return {"ok": True, "events": events}
    except HTTPException:
        raise  # auth failures must not masquerade as "Calendar unavailable"
    except Exception as e:
        logger.warning(f"Calendar widget error: {e}")
        return {"ok": False, "error": "Calendar unavailable", "events": []}
