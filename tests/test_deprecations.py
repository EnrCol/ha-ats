"""Repairs warnings for the options and sensors removed in the next release."""
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ats.const import CONF_BASE_URL, CONF_COOKIE, DEFAULT_BASE_URL, DOMAIN
from custom_components.ats.deprecations import _async_check, uses_legacy_options


def _entry(**data):
    return MockConfigEntry(domain=DOMAIN, data={CONF_BASE_URL: DEFAULT_BASE_URL, CONF_USERNAME: "u", CONF_PASSWORD: "p", **data})


def test_legacy_options_detection():
    assert not uses_legacy_options(_entry())
    assert uses_legacy_options(_entry(**{CONF_COOKIE: "x=1"}))
    assert uses_legacy_options(_entry(**{CONF_BASE_URL: "https://altro.example"}))


async def _setup(hass: HomeAssistant, automations: list) -> tuple[MockConfigEntry, er.RegistryEntry]:
    entry = _entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    details = registry.async_get_or_create(
        "sensor", DOMAIN, f"{entry.entry_id}_invoice_details", suggested_object_id="ats_dettagli_fatture"
    )
    assert await async_setup_component(hass, "automation", {"automation": automations})
    assert await async_setup_component(hass, "script", {})
    await hass.async_block_till_done()
    return entry, details


async def test_no_issue_when_unused(hass: HomeAssistant):
    entry, _ = await _setup(hass, [])
    _async_check(hass, entry)
    issues = ir.async_get(hass)
    assert issues.async_get_issue(DOMAIN, f"deprecated_sensors_{entry.entry_id}") is None
    assert issues.async_get_issue(DOMAIN, f"legacy_options_{entry.entry_id}") is None


async def test_issue_names_sensor_and_automation(hass: HomeAssistant):
    entry, details = await _setup(hass, [{
        "alias": "Usa dettagli",
        "triggers": [{"trigger": "state", "entity_id": "sensor.ats_dettagli_fatture"}],
        "actions": [],
    }])
    _async_check(hass, entry)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"deprecated_sensors_{entry.entry_id}")
    assert issue is not None
    assert issue.translation_placeholders["entities"] == details.entity_id
    assert issue.translation_placeholders["items"] == "automation.usa_dettagli"


async def test_check_at_started_runs_in_event_loop(hass: HomeAssistant):
    """The start-up check is a callback: no thread-safety error from the issue registry."""
    from homeassistant.core import CoreState

    from custom_components.ats.deprecations import async_setup_deprecation_checks

    entry, _ = await _setup(hass, [])
    hass.set_state(CoreState.not_running)
    async_setup_deprecation_checks(hass, entry)
    ir.async_create_issue(
        hass, DOMAIN, f"legacy_options_{entry.entry_id}", is_fixable=False,
        severity=ir.IssueSeverity.WARNING, translation_key="legacy_options",
    )
    hass.set_state(CoreState.running)
    hass.bus.async_fire("homeassistant_started")
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"legacy_options_{entry.entry_id}") is None
