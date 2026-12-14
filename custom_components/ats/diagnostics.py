"""Diagnostics for ATS: shape of the data, never credentials, identifiers or addresses."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import CONF_COOKIE, CONF_SELECTED_SUPPLIES, DOMAIN

TO_REDACT = {CONF_USERNAME, CONF_PASSWORD, CONF_COOKIE, CONF_SELECTED_SUPPLIES}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    data = (coordinator.data if coordinator else None) or {}
    return {
        "entry": {
            "version": entry.version,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "coordinator": {
            "loaded": coordinator is not None,
            "mode": getattr(coordinator, "mode", None),
            "last_update_success": getattr(coordinator, "last_update_success", None),
            "supplies": len(data.get("supplies") or []),
            "invoices": len(data.get("invoices") or []),
            "invoices_with_pdf": sum(1 for i in data.get("invoices") or [] if i.get("PdfExist") is True),
            "readings": len(data.get("readings") or []),
        },
    }
