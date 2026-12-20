"""Data providers: where station measurements and forecasts come from.

* ``fixtures``  – named, clearly labelled made-up scenarios (offline, for tests and demos).
* ``openaq``    – measured station data from OpenAQ v3 (needs a free API key).
* ``openmeteo`` – modelled CAMS forecast from the Open-Meteo Air Quality API (no key).

Providers never raise on network or server failures: they return a result whose
``status`` says what went wrong, so the app can show "provider unavailable"
instead of crashing.
"""
