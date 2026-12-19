"""Repairs warnings for what the next release removes (shown only to users it affects)."""

from __future__ import annotations

from homeassistant.components.automation import automations_with_entity
from homeassistant.components.script import scripts_with_entity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.start import async_at_started

from .const import (
    CONF_BASE_URL,
    CONF_COOKIE,
    CONF_INVOICE_PATH,
    CONF_READING_PATH,
    CONF_SUPPLY_PATH,
    DEFAULT_BASE_URL,
    DEPRECATED_METRICS,
    DOMAIN,
)


def uses_legacy_options(entry: ConfigEntry) -> bool:
    """Manual cookie, hand-written API paths or another portal URL: the old manual setup."""
    data = {**entry.data, **entry.options}
    if str(data.get(CONF_BASE_URL) or DEFAULT_BASE_URL).rstrip("/") != DEFAULT_BASE_URL:
        return True
    return any(str(data.get(key) or "").strip() for key in (CONF_COOKIE, CONF_SUPPLY_PATH, CONF_INVOICE_PATH, CONF_READING_PATH))


@callback
def _async_check(hass: HomeAssistant, entry: ConfigEntry) -> None:
    legacy_id = f"legacy_options_{entry.entry_id}"
    if uses_legacy_options(entry):
        ir.async_create_issue(
            hass, DOMAIN, legacy_id,
            is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key="legacy_options",
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, legacy_id)

    registry = er.async_get(hass)
    entities: list[str] = []
    users: set[str] = set()
    for key in DEPRECATED_METRICS.values():
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        if entity_id is None:
            continue
        found = set(automations_with_entity(hass, entity_id)) | set(scripts_with_entity(hass, entity_id))
        if found:
            entities.append(entity_id)
            users |= found
    sensors_id = f"deprecated_sensors_{entry.entry_id}"
    if entities:
        ir.async_create_issue(
            hass, DOMAIN, sensors_id,
            is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key="deprecated_sensors",
            translation_placeholders={
                "entities": ", ".join(sorted(entities)),
                "items": ", ".join(sorted(users)),
                "replacement": "sensor.ats_fatture_presenti",
            },
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, sensors_id)


@callback
def async_setup_deprecation_checks(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Check once Home Assistant has started: automations and scripts are loaded by then."""

    @callback
    def _async_check_at_started(_hass: HomeAssistant) -> None:
        # A plain lambda is not a callback: Home Assistant would run it in the executor,
        # and the issue registry must be changed from the event loop.
        _async_check(hass, entry)

    entry.async_on_unload(async_at_started(hass, _async_check_at_started))
