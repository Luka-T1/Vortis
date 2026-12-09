"""
actions/weather_report.py - the weather, as real numbers, for the model to say.

A tool that answers a factual question must hand back the facts: opening a web
search in the browser left the model without a single number, and it made the
weather up. The numbers come from MET Norway (core/weather_met: no key, the
place from OpenStreetMap); if that cannot be reached, from Open-Meteo
(core/cloud.weather_today), today only.

No city given: the city the user told the assistant (memory, identity.city).
Without one, the tool asks.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations


def _remembered_city() -> str:
    try:
        from memory.memory_manager import load_memory
        city = (load_memory().get("identity") or {}).get("city") or {}
        value = city.get("value") if isinstance(city, dict) else city
        return str(value or "").strip()
    except Exception:
        return ""


def _mm(value) -> str:
    return "no rain" if not value else f"{value} mm rain"


def _closing(when: str, source: str) -> list[str]:
    return [
        f"The user asked about: {when or 'now'}. Say it briefly, from these numbers only - "
        f"never add weather that is not here. Symbols are MET's names (heavyrain = heavy "
        f"rain). Credit if asked: {source}.",
        "This report holds the weather and the sun's rise and set, nothing else. If the user "
        "asked about anything else, it is not here: get it with web_search, and never "
        "estimate it from these numbers.",
    ]


def facts_for(city: str, when: str = "") -> str:
    """The weather as one block of facts for the model. Raises on failure."""
    from core import weather_met
    fc = weather_met.forecast_days(city)
    now, days = fc["now"], fc["daily"]
    lines = [
        f"Weather for {fc['place']}, from MET Norway.",
        f"NOW: {now['symbol'] or 'unknown'}, {now['temp_c']}°C (feels {now['feels_c']}°C), "
        f"humidity {now['humidity']}%, wind {now['wind_kmh']} km/h, "
        f"{_mm(now['rain_mm_next_hour'])} in the next hour.",
    ]
    if days:
        d = days[0]
        lines.append(f"TODAY: {d['symbol']}, {d['min_c']}..{d['max_c']}°C, {_mm(d['rain_mm'])}"
                     + (f" ({d['rain_pct']}% chance)" if d['rain_pct'] is not None else "")
                     + (f", sunrise {d['sunrise']}, sunset {d['sunset']}" if d['sunrise'] else "")
                     + ".")
        if days[1:]:
            lines.append("NEXT DAYS: " + "; ".join(
                f"{x['date']}: {x['symbol']}, {x['min_c']}..{x['max_c']}°C, {_mm(x['rain_mm'])}"
                for x in days[1:]) + ".")
    return "\n".join(lines + _closing(when, fc["source"]))


def _fallback_facts(city: str, when: str) -> str:
    """Today only, from Open-Meteo, when MET cannot be reached."""
    from core import cloud
    w = cloud.weather_today(city)
    lines = [f"Weather for {w['place']}, from Open-Meteo (today only; no forecast for later days).",
             f"NOW: {w.get('now') or 'unknown'}, {w.get('now_c')}°C.",
             f"TODAY: {w.get('today') or 'unknown'}, {w.get('min_c')}..{w.get('max_c')}°C, "
             f"rain chance {w.get('rain_chance_pct')}%, wind up to {w.get('wind_max_kmh')} km/h."]
    return "\n".join(lines + _closing(when, "Open-Meteo"))


def weather_action(parameters: dict, player=None, session_memory=None) -> str:
    from core import outcome
    city = str((parameters or {}).get("city") or "").strip() or _remembered_city()
    when = str((parameters or {}).get("time") or "").strip()
    if not city:
        return outcome.ask("weather_report", "which city the user wants the weather for")
    try:
        text = facts_for(city, when)
    except Exception as e:
        reason = str(e) or type(e).__name__
        _log(f"MET Norway could not give the weather for {city} ({reason}); trying Open-Meteo.", player)
        try:
            text = _fallback_facts(city, when)
        except Exception as e2:
            reason2 = str(e2) or type(e2).__name__
            _log(f"The weather for {city} could not be fetched: {reason2}", player)
            return outcome.failed("weather_report",
                                  f"the weather for {city} could not be fetched ({reason}); "
                                  f"say so - do not guess the weather")
    _log(f"Weather for {city} fetched.", player)
    if session_memory:
        try:
            session_memory.set_last_search(query=f"weather {city} {when}".strip(), response=text)
        except Exception:
            pass
    return text


def _log(message: str, player=None) -> None:
    print(f"[Weather] {message}")
    if player:
        try:
            from memory.config_manager import get_assistant_name
            player.write_log(f"{get_assistant_name()}: {message}")
        except Exception:
            pass


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "weather_report",
    "description": (
        "The real weather - now, today and the next days - for a city, from a weather "
        "service. Call it for ANY question about weather, temperature, rain, wind or the "
        "forecast, and answer only from what it returns; never state the weather without "
        "it. Without a city it uses the city the user lives in, if known. It holds the "
        "weather and the sun's rise and set only: any other time or schedule of a place "
        "or a day is web_search."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "city": {"type": "STRING", "description": "City name, in any language (optional)"},
            "time": {"type": "STRING",
                     "description": "What the user asked about: 'now', 'today', 'tomorrow', 'weekend'"},
        },
        "required": [],
    },
    "handler": weather_action,
}
