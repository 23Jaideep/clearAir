# Saved provider responses

| File | Origin |
|---|---|
| `openmeteo_delhi.json` | **Real** response captured 2026-12-19 from the Open-Meteo Air Quality API for 28.6139, 77.2090 (`hourly=pm2_5,pm10&timeformat=unixtime&timezone=GMT&forecast_days=2`). Data: Open-Meteo.com / CAMS (CC BY 4.0). |
| `real_openaq_locations_delhi_p1.json`, `real_openaq_latest_{6358,6254594,4712609}.json` | **Real** OpenAQ v3 responses captured 2026-12-19 ~15:50 UTC for 28.6139, 77.2090, radius 25 km (page 1 of >100 locations), via `probe_providers.py near --save-raw`. Response bodies only; no request headers or API key. |
| `openaq_locations.json`, `openaq_latest_101.json`, `openaq_latest_104.json` | **Hand-written** edge cases in the real response format (ozone-only site, silent station, missing coordinates, low-cost sensor). Station names, ids and values are invented. |
| `real_geoapify_places_dhanbad.json` | **Real** Geoapify Places response captured 2026-12-20 for 23.7957, 86.4304 (`categories=sport.pitch,sport.stadium,sport.sports_centre`, 10 km circle, `limit=100`; 15 places, 2 tagged cricket). Response body only; no API key. Data © OpenStreetMap contributors (ODbL), via Geoapify. |
| `real_geoapify_autocomplete_dadar.json` | **Real** Geoapify Autocomplete response captured 2026-12-20 for `text=Dadar, Mumbai&filter=countrycode:in&limit=5&format=json&lang=en`. Response body only; no API key. Data © OpenStreetMap contributors (ODbL), via Geoapify. |

Tests must never make network calls; they read these files.
