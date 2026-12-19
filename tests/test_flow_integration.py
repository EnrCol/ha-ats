"""End-to-end config flow using the HA test harness. Fictional data only."""
import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResultType

from custom_components.ats.const import (
    DOMAIN, CONF_BASE_URL, CONF_SUPPLY_PATH, CONF_INVOICE_PATH,
    CONF_READING_PATH, CONF_COOKIE, CONF_SELECTED_SUPPLIES, DEFAULT_BASE_URL,
)

FAKE_AT = "00000000-1111-2222-3333-444444444444"


@pytest.fixture(autouse=True)
def patch_entry_setup(monkeypatch):
    async def setup(hass, entry):
        return True

    monkeypatch.setattr("custom_components.ats.async_setup_entry", setup)


@pytest.fixture
def patch_validate(monkeypatch):
    async def ok_login(username, password, *, supplies):
        supplies.append({"SupplyNo": "TEST-1", "Active": True})
        return None

    monkeypatch.setattr("custom_components.ats.config_flow._validate_portal_credentials", ok_login)


async def test_auto_flow_creates_entry(hass, patch_validate):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_USERNAME: "user",
            CONF_PASSWORD: "pw",
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    entry = result["result"]
    # One entry per ATS account: the unique ID is the username (lower case).
    assert entry.unique_id == "user"
    assert entry.data[CONF_USERNAME] == "user"
    assert entry.data.get(CONF_SUPPLY_PATH, "") == ""
    assert entry.data.get(CONF_INVOICE_PATH, "") == ""
    assert entry.data[CONF_SELECTED_SUPPLIES] == ["TEST-1"]


async def test_second_entry_aborts(hass, patch_validate):
    # First entry
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    await hass.config_entries.flow.async_configure(
        r["flow_id"],
        {CONF_USERNAME: "u", CONF_PASSWORD: "p"},
    )
    # Second entry must abort (one instance)
    r2 = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r2 = await hass.config_entries.flow.async_configure(
        r2["flow_id"],
        {CONF_USERNAME: "u", CONF_PASSWORD: "p"},
    )
    assert r2["type"] == FlowResultType.ABORT


async def test_new_user_form_has_only_credentials(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM
    assert {field.schema for field in result["data_schema"].schema} == {
        CONF_USERNAME, CONF_PASSWORD
    }


async def test_coordinator_accepts_config_entry(hass):
    """The coordinator must construct on the running HA version with config_entry
    passed through to DataUpdateCoordinator (required from HA 2026.8)."""
    from datetime import timedelta
    from custom_components.ats.coordinator import ATSCoordinator, MODE_AUTO
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    c = ATSCoordinator(
        hass=hass,
        base_url=DEFAULT_BASE_URL,
        supply_path="",
        invoice_path="",
        reading_path="",
        cookie="",
        update_interval=timedelta(minutes=60),
        username="u",
        password="p",
        config_entry=entry,
    )
    assert c.mode == MODE_AUTO
    assert c.config_entry is entry


async def test_multiple_active_supplies_can_be_selected(hass, monkeypatch):
    async def discover(username, password, *, supplies):
        supplies.extend([
            {"SupplyNo": "TEST-1", "Active": True},
            {"SupplyNo": "TEST-2", "Active": True},
            {"SupplyNo": "OLD", "Active": False},
        ])
        return None

    monkeypatch.setattr("custom_components.ats.config_flow._validate_portal_credentials", discover)
    start = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    flow_id = start["flow_id"]
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_USERNAME: "user", CONF_PASSWORD: "pw"}
    )
    assert result["step_id"] == "supplies"
    schema = result["data_schema"]
    assert {option["value"] for option in next(iter(schema.schema.values())).config["options"]} == {
        "TEST-1", "TEST-2"
    }
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_SELECTED_SUPPLIES: ["TEST-2"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].data[CONF_SELECTED_SUPPLIES] == ["TEST-2"]


async def test_second_account_allowed_same_account_refused(hass, patch_validate):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    MockConfigEntry(domain=DOMAIN, unique_id="user", data={CONF_USERNAME: "user"}).add_to_hass(hass)
    for username, expected in (("USER", FlowResultType.ABORT), ("other", FlowResultType.CREATE_ENTRY)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_USERNAME: username, CONF_PASSWORD: "pw"}
        )
        assert result["type"] == expected
