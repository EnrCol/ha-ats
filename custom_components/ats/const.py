DOMAIN = "ats"
CONF_BASE_URL = "base_url"
CONF_SUPPLY_PATH = "supply_path"
CONF_INVOICE_PATH = "invoice_path"
CONF_READING_PATH = "reading_path"
CONF_COOKIE = "cookie"
CONF_SELECTED_SUPPLIES = "selected_supplies"
CONF_SCAN_INTERVAL = "scan_interval"
DEFAULT_BASE_URL = "https://sgc.altotrevigianoservizi.it"
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 5
MAX_SCAN_INTERVAL = 1440
PLATFORMS = ["sensor"]
# No version number: it went stale at every release.
USER_AGENT = "HomeAssistant-ATS"
# Raw "Dettagli" sensors, replaced by the invoice history attributes: removed in the next release.
# metric -> unique_id key
DEPRECATED_METRICS = {
    "supply_details": "active_supply_details",
    "invoice_details": "invoice_details",
    "reading_details": "reading_details",
}
