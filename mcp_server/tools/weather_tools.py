import time
import json
import urllib.request
import urllib.parse
import urllib.error
from typing import Any, Dict
from mcp_server.utils.error_handler import handle_tool_errors
from mcp_server.utils.rate_limiter import geocode_cache

# WMO Weather interpretation codes (WW)
WMO_WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail"
}


def _fetch_json_with_retry(url: str, max_retries: int = 3, timeout: float = 8.0) -> Dict[str, Any]:
    """Fetch JSON over HTTP with exponential backoff on transient network or 5xx errors."""
    delay = 0.8
    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Google-MCP-Server/2.1"})
            with urllib.request.urlopen(req, timeout=timeout) as res:
                return json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise
        except Exception as e:
            last_err = e
            if attempt < max_retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise
    raise last_err


def _geocode_location(location_name: str) -> Dict[str, Any]:
    """Geocode a city or place name to latitude and longitude using Open-Meteo Geocoding API (cached 24h)."""
    clean_name = location_name.strip()
    cache_key = f"geo:{clean_name.lower()}"
    cached = geocode_cache.get(cache_key)
    if cached is not None:
        return cached

    encoded_name = urllib.parse.quote(clean_name)
    geo_url = f"https://geocoding-api.open-meteo.com/v1/search?name={encoded_name}&count=1&language=en&format=json"
    data = _fetch_json_with_retry(geo_url)

    results = data.get("results")
    if not results:
        raise ValueError(f"Could not find coordinates for location '{location_name}'. Please verify the city name.")

    best = results[0]
    geo_info = {
        "name": best.get("name", clean_name),
        "country": best.get("country", ""),
        "admin1": best.get("admin1", ""),
        "latitude": best.get("latitude"),
        "longitude": best.get("longitude"),
        "timezone": best.get("timezone", "auto")
    }
    geocode_cache.set(cache_key, geo_info)
    return geo_info


@handle_tool_errors
def weather_get_current(location: str) -> Dict[str, Any]:
    """
    Fetch real-time current weather conditions for any city or location worldwide.
    Returns temperature (°C and °F), weather condition, feels-like temperature,
    humidity percentage, precipitation, and wind speed.
    """
    geo = _geocode_location(location)
    lat = geo["latitude"]
    lon = geo["longitude"]

    weather_url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m"
        "&timezone=auto"
    )
    data = _fetch_json_with_retry(weather_url)

    curr = data.get("current", {})
    temp_c = curr.get("temperature_2m", 0.0)
    temp_f = round((temp_c * 9 / 5) + 32, 1)
    apparent_c = curr.get("apparent_temperature", 0.0)
    apparent_f = round((apparent_c * 9 / 5) + 32, 1)
    w_code = curr.get("weather_code", 0)
    condition = WMO_WEATHER_CODES.get(w_code, "Clear/Unknown")

    loc_str = f"{geo['name']}, {geo['country']}" if geo['country'] else geo['name']
    if geo.get("admin1") and geo.get("admin1") != geo['name']:
        loc_str = f"{geo['name']}, {geo['admin1']}, {geo['country']}"

    return {
        "location": loc_str,
        "temperature_celsius": temp_c,
        "temperature_fahrenheit": temp_f,
        "feels_like_celsius": apparent_c,
        "feels_like_fahrenheit": apparent_f,
        "condition": condition,
        "weather_code": w_code,
        "humidity_percent": curr.get("relative_humidity_2m", 0),
        "precipitation_mm": curr.get("precipitation", 0.0),
        "wind_speed_kmh": curr.get("wind_speed_10m", 0.0),
        "timestamp": curr.get("time", "")
    }


@handle_tool_errors
def weather_get_forecast(location: str, days: int = 5) -> Dict[str, Any]:
    """
    Fetch daily weather forecast (up to 7 days) for any location worldwide.
    Returns daily max/min temperatures, precipitation chance, and expected conditions.
    """
    days = min(max(1, int(days)), 7)
    geo = _geocode_location(location)
    lat = geo["latitude"]
    lon = geo["longitude"]

    forecast_url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        f"&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max"
        f"&forecast_days={days}&timezone=auto"
    )
    data = _fetch_json_with_retry(forecast_url)

    daily = data.get("daily", {})
    dates = daily.get("time", [])
    max_temps = daily.get("temperature_2m_max", [])
    min_temps = daily.get("temperature_2m_min", [])
    precip_probs = daily.get("precipitation_probability_max", [])
    weather_codes = daily.get("weather_code", [])

    daily_forecasts = []
    for i in range(len(dates)):
        t_max_c = max_temps[i] if i < len(max_temps) else 0.0
        t_min_c = min_temps[i] if i < len(min_temps) else 0.0
        code = weather_codes[i] if i < len(weather_codes) else 0
        daily_forecasts.append({
            "date": dates[i],
            "max_temp_celsius": t_max_c,
            "max_temp_fahrenheit": round((t_max_c * 9 / 5) + 32, 1),
            "min_temp_celsius": t_min_c,
            "min_temp_fahrenheit": round((t_min_c * 9 / 5) + 32, 1),
            "condition": WMO_WEATHER_CODES.get(code, "Clear"),
            "precipitation_probability_percent": precip_probs[i] if i < len(precip_probs) else 0
        })

    loc_str = f"{geo['name']}, {geo['country']}" if geo['country'] else geo['name']
    return {
        "location": loc_str,
        "days": days,
        "forecast": daily_forecasts
    }
