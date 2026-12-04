import os
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

import requests
from flask import Flask, jsonify, request, send_from_directory
from dotenv import load_dotenv

load_dotenv()
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# static_folder=None: do NOT serve the whole project folder (that would expose app.py / .env).
app = Flask(__name__, static_folder=None)
API_KEY = os.getenv("NAVAMSHA_API_KEY", "").strip()
API_BASE = "https://api.navamsha.in/api/v1/panchang"
DEFAULT_LAT = float(os.getenv("LATITUDE", "16.8145"))
DEFAULT_LON = float(os.getenv("LONGITUDE", "81.5260"))
DEFAULT_TZ = float(os.getenv("TIMEZONE", "5.5"))
IST = ZoneInfo("Asia/Kolkata")

@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "kukkuta_shastra_pro.html")

@app.get("/assets/<path:filename>")
def assets(filename):
    # Only the assets/ folder (logo, icons) is public.
    return send_from_directory(os.path.join(BASE_DIR, "assets"), filename, max_age=86400)

def request_api(endpoint, local_dt, lat, lon, tz):
    payload = {
        "year": local_dt.year, "month": local_dt.month, "date": local_dt.day,
        "hours": local_dt.hour, "minutes": local_dt.minute,
        "seconds": local_dt.second, "latitude": lat, "longitude": lon,
        "timezone": tz,
    }
    response = requests.post(
        f"{API_BASE}/{endpoint}",
        headers={"X-API-Key": API_KEY, "Content-Type": "application/json"},
        json=payload, timeout=20,
    )
    response.raise_for_status()
    body = response.json()
    return body.get("output", body)

def get_nakshatra_object(result):
    # Dedicated /nakshatra endpoint can return its data directly or nested.
    value = result.get("nakshatra", result)
    return value if isinstance(value, dict) else {}

def parse_transition(value, day):
    """Accept ISO datetime or local clock text from the provider; never estimate a transition."""
    if not value:
        return None
    if isinstance(value, dict):
        value = value.get("datetime") or value.get("date_time") or value.get("time") or value.get("value")
    if not value:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo:
            return parsed.astimezone(IST)
        return parsed.replace(tzinfo=IST)
    except ValueError:
        pass
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p"):
        try:
            t = datetime.strptime(text, fmt).time()
            return datetime.combine(day, t, tzinfo=IST)
        except ValueError:
            continue
    return None


def lookup_nakshatra(at, lat, lon, tz):
    result = request_api("nakshatra", at, lat, lon, tz)
    obj = get_nakshatra_object(result)
    return (obj.get("name") or result.get("name"), obj, result)

def find_api_transition(start_dt, start_name, day_end, lat, lon, tz):
    """Find the next API-reported Nakshatra change; binary-search to minute if no end time is supplied."""
    cursor = start_dt
    step = timedelta(hours=2)
    while cursor < day_end:
        probe = min(cursor + step, day_end)
        name, _, _ = lookup_nakshatra(probe, lat, lon, tz)
        if name and name != start_name:
            lo, hi = cursor, probe
            # Locate the first minute whose API Nakshatra differs from start_name.
            for _ in range(12):
                if (hi - lo).total_seconds() <= 60:
                    break
                mid = lo + (hi - lo) / 2
                mid = mid.replace(second=0, microsecond=0)
                mid_name, _, _ = lookup_nakshatra(mid, lat, lon, tz)
                if mid_name == start_name:
                    lo = mid
                else:
                    hi = mid
            return hi.replace(second=0, microsecond=0)
        cursor = probe
    return None

def get_end_time(nak_obj, result):
    for source in (nak_obj, result):
        for key in ("end_time", "endTime", "ends_at", "end_datetime", "end_datetime_local", "transition_time"):
            if source.get(key):
                return source[key]
    return None

@app.get("/api/panchang")
def panchang():
    if not API_KEY:
        return jsonify({"error": "NAVAMSHA_API_KEY is not configured on the server"}), 503
    try:
        chosen = date.fromisoformat(request.args.get("date", date.today().isoformat()))
        lat = float(request.args.get("latitude", DEFAULT_LAT))
        lon = float(request.args.get("longitude", DEFAULT_LON))
        tz = float(request.args.get("timezone", DEFAULT_TZ))
        midnight = datetime(chosen.year, chosen.month, chosen.day, 0, 1, tzinfo=IST)
        morning = datetime(chosen.year, chosen.month, chosen.day, 6, 0, tzinfo=IST)

        # Main daily Panchang response (weekday/tithi and a fallback current nakshatra).
        result = request_api("full", morning, lat, lon, tz)
        tithi = result.get("tithi", {}) or {}
        full_nak = result.get("nakshatra", {}) or {}

        # Build the selected day's Nakshatra intervals by querying the API at intervals.
        # This avoids trusting an optional/missing end_time field from the provider.
        day_start = datetime(chosen.year, chosen.month, chosen.day, 0, 0, tzinfo=IST)
        day_end = day_start + timedelta(days=1)

        def api_name(at):
            name, obj, raw = lookup_nakshatra(at, lat, lon, tz)
            return name, obj, raw

        first_name, first_obj, first_raw = api_name(day_start + timedelta(minutes=1))
        if not first_name:
            first_name = full_nak.get("name")

        transitions = []
        if first_name:
            active_name = first_name
            cursor = day_start
            step = timedelta(hours=2)
            while cursor < day_end:
                probe = min(cursor + step, day_end - timedelta(minutes=1))
                probe_name, _, _ = api_name(probe)
                if probe_name and probe_name != active_name:
                    lo, hi = cursor, probe
                    # Binary search the API-reported transition to the nearest minute.
                    for _ in range(14):
                        if (hi - lo).total_seconds() <= 60:
                            break
                        mid = lo + (hi - lo) / 2
                        mid = mid.replace(second=0, microsecond=0)
                        mid_name, _, _ = api_name(mid)
                        if mid_name == active_name:
                            lo = mid
                        else:
                            hi = mid
                    boundary = hi.replace(second=0, microsecond=0)
                    transitions.append({"at": boundary, "name": probe_name})
                    active_name = probe_name
                cursor = probe
                if cursor >= day_end - timedelta(minutes=1):
                    break

        def label_time(dt):
            if not dt:
                return "API సమయం లేదు"
            prefix = "నిన్న " if dt.date() < chosen else ("రేపు " if dt.date() > chosen else "")
            return prefix + dt.strftime("%I:%M %p").lstrip("0")

        items = []
        if first_name:
            # If the same Nakshatra was already active before midnight, find its real start.
            first_start = day_start
            back_cursor = day_start
            back_name = first_name
            for _ in range(12):
                probe = back_cursor - timedelta(hours=2)
                prev_name, _, _ = api_name(probe)
                if prev_name and prev_name != first_name:
                    lo, hi = probe, back_cursor
                    for _ in range(14):
                        if (hi - lo).total_seconds() <= 60:
                            break
                        mid = (lo + (hi - lo) / 2).replace(second=0, microsecond=0)
                        mid_name, _, _ = api_name(mid)
                        if mid_name == prev_name:
                            lo = mid
                        else:
                            hi = mid
                    first_start = hi.replace(second=0, microsecond=0)
                    break
                back_cursor = probe
            boundaries = [x["at"] for x in transitions]
            names = [first_name] + [x["name"] for x in transitions]
            starts = [first_start] + boundaries
            ends = boundaries + [day_end]
            for idx, name in enumerate(names):
                # Keep only Nakshatras active for at least part of the selected local date.
                if starts[idx] < day_end and ends[idx] > day_start:
                    items.append({
                        "name": name,
                        "start_time": label_time(starts[idx]),
                        "end_time": label_time(ends[idx]),
                        "start_datetime": starts[idx].isoformat(),
                        "end_datetime": ends[idx].isoformat(),
                    })

        # Get sunrise/sunset and moonrise/moonset from their dedicated API endpoints.
        sun = {}
        moon = {}
        try:
            sun_result = request_api("sun-times", morning, lat, lon, tz)
            sun = sun_result.get("sun", sun_result.get("sun_times", sun_result)) or {}
        except requests.RequestException:
            app.logger.exception("Navamsha sun-times request failed")

        try:
            moon_result = request_api("moon-times", morning, lat, lon, tz)
            moon = moon_result.get("moon", moon_result.get("moon_times", moon_result)) or {}
        except requests.RequestException:
            app.logger.exception("Navamsha moon-times request failed")

        def event_time(data, *keys):
            for key in keys:
                value = data.get(key)
                if value:
                    if isinstance(value, dict):
                        value = value.get("time") or value.get("datetime") or value.get("date_time") or value.get("value")
                    if value:
                        return value
            return None

        sunrise = event_time(sun, "sunrise", "sunrise_time", "sunrise_at")
        sunset = event_time(sun, "sunset", "sunset_time", "sunset_at")
        moonrise = event_time(moon, "moonrise", "moonrise_time", "moonrise_at")
        moonset = event_time(moon, "moonset", "moonset_time", "moonset_at")

        return jsonify({
            "nakshatra": {"name": full_nak.get("name") or (items[0]["name"] if items else None), "pada": full_nak.get("pada"), "lord": full_nak.get("lord")},
            "nakshatras": items,
            "tithi": {"name": tithi.get("name"), "paksha": tithi.get("paksha")},
            "sun": {"sunrise": sunrise, "sunset": sunset},
            "moon": {"moonrise": moonrise, "moonset": moonset},
            "source": "Navamsha Panchang API",
        })
    except requests.RequestException as exc:
        return jsonify({"error": "Panchang API request failed", "details": str(exc)}), 502
    except (ValueError, TypeError) as exc:
        return jsonify({"error": "Invalid request", "details": str(exc)}), 400

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
