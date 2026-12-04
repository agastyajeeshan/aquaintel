from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from app.core.weather_service import WeatherService


def test_open_meteo_uses_model_values_and_utc_observation_time(monkeypatch):
    payload = {
        "time": "2026-12-04T12:30",
        "temperature_2m": 24.2,
        "relative_humidity_2m": 90,
        "precipitation": 0.0,
        "weather_code": 1,
        "cloud_cover": 34,
        "surface_pressure": 1013,
        "wind_speed_10m": 3.9,
        "wind_direction_10m": 68,
        "shortwave_radiation": 0,
        "precipitation_probability": 0,
    }
    response = Mock()
    response.json.return_value = {"current": payload}
    get = Mock(return_value=response)
    monkeypatch.setattr("app.core.weather_service.requests.get", get)
    monkeypatch.setenv("WEATHER_PROVIDER", "open_meteo")

    service = WeatherService()
    weather = service.get_current_weather()
    assert not weather.is_simulated
    assert weather.rainfall_probability_pct == 0
    assert weather.solar_radiation_wm2 == 0
    assert datetime.fromisoformat(weather.timestamp_utc).tzinfo == timezone.utc
    assert service.get_current_weather() is weather
    assert get.call_count == 1

    payload["temperature_2m"] = None
    with pytest.raises(ValueError, match="temperature_2m"):
        service._fetch_open_meteo()
    fallback = service.get_current_weather(force_refresh=True)
    assert fallback.is_simulated
