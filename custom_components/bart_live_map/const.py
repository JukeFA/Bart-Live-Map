from datetime import timedelta

DOMAIN = "bart_live_map"
PLATFORMS = ["sensor"]
CONF_API_KEY = "api_key"
UPDATE_INTERVAL = timedelta(seconds=30)

GTFS_SCHEDULE_URL = "https://www.bart.gov/dev/schedules/google_transit.zip"
TRIP_UPDATES_URL = "https://api.bart.gov/gtfsrt/tripupdate.aspx"
ALERTS_URL = "https://api.bart.gov/gtfsrt/alerts.aspx"
ETD_URL = "https://api.bart.gov/api/etd.aspx"
ETD_UPDATE_INTERVAL = timedelta(minutes=2)
