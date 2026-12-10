"""Entries created up to 0.4.x had the fixed unique ID "ats_portal": setup moves them to the username."""
from unittest.mock import patch

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ats.const import CONF_BASE_URL, DEFAULT_BASE_URL, DOMAIN


async def test_legacy_unique_id_becomes_username(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="ats_portal",
        data={CONF_BASE_URL: DEFAULT_BASE_URL, CONF_USERNAME: " Mario.Rossi ", CONF_PASSWORD: "pw"},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.ats.ATSCoordinator.async_config_entry_first_refresh", side_effect=RuntimeError):
        await hass.config_entries.async_setup(entry.entry_id)
    assert entry.unique_id == "mario.rossi"
