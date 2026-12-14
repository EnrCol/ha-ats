from __future__ import annotations

from datetime import timedelta
import asyncio
import logging
from pathlib import Path

from aiohttp import web
import voluptuous as vol
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir

from .const import (
    CONF_BASE_URL,
    CONF_COOKIE,
    CONF_INVOICE_PATH,
    CONF_READING_PATH,
    CONF_SCAN_INTERVAL as ATS_SCAN_INTERVAL,
    CONF_SUPPLY_PATH,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    PLATFORMS,
)
from .card_resource import async_register_card, async_unregister_card
from .coordinator import ATSCoordinator
from .deprecations import async_setup_deprecation_checks
from .invoice_download import (
    _PDF_ROOT,
    _SAFE_NAME,
    _invoice_identity,
    _supply_code,
    ATSInvoiceDownloadError,
    archive_supply_numbers,
    async_download_invoice,
    async_fetch_invoice_pdf,
    download_name,
    invoice_filename,
    invoice_issued,
    nas_archive,
)

_LOGGER = logging.getLogger(__name__)
_DOWNLOAD_LOCK = f"{DOMAIN}_download_lock"
CARD_URL_PATH = "/ats_static/invoice-history-card.js"
_CARD_FILE = Path(__file__).parent / "www" / "invoice-history-card.js"
_LEGACY_UNIQUE_ID = "ats_portal"

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


class ATSInvoicePDFView(HomeAssistantView):
    """Serve known ATS invoices to authenticated HA users, fetching missing PDFs on demand."""

    url = "/api/ats/invoice/{year}/{number}"
    name = "api:ats:invoice"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request, year: str, number: str) -> web.StreamResponse:
        if (
            len(year) != 4
            or not year.isascii()
            or not year.isdecimal()
            or not 2000 <= int(year) <= 2100
            or _SAFE_NAME.fullmatch(number) is None
        ):
            raise web.HTTPNotFound()

        # A valid file path alone is insufficient: the invoice must also
        # belong to an ATS account currently loaded in this HA instance.
        matching_invoice = False
        matched_supply = None
        matched_coordinator = None
        matched_issued = None
        matched_invoice = None
        for coordinator in self._hass.data.get(DOMAIN, {}).values():
            for invoice in (coordinator.data or {}).get("invoices") or []:
                if invoice.get("PdfExist") is not True:
                    continue
                try:
                    invoice_number, invoice_supply, invoice_year = _invoice_identity(invoice)
                except ATSInvoiceDownloadError:
                    continue
                if invoice_number == number and str(invoice_year) == year:
                    matching_invoice = True
                    matched_issued = invoice_issued(invoice)
                    matched_invoice = invoice
                    matched_supply = invoice_supply
                    matched_coordinator = coordinator
                    break
            if matching_invoice:
                break
        if not matching_invoice or matched_coordinator is None:
            raise web.HTTPNotFound()

        try:
            archive = await nas_archive(self._hass)
            excluded = archive is not None and matched_supply not in archive_supply_numbers(matched_coordinator, archive)
            if excluded:
                archive = None  # make existing historic local copies readable without archiving them
            filename = await invoice_filename(
                self._hass, archive, year, number, matched_issued, matched_supply
            )
        except ATSInvoiceDownloadError as err:
            raise web.HTTPServiceUnavailable(text=str(err)) from None
        root = archive.root if archive else _PDF_ROOT
        # Never follow a link outside the private ATS archive. This check
        # and the filesystem lookup run in an executor.
        def _allowed_file() -> bool:
            return (
                filename.is_file()
                and filename.resolve().is_relative_to(root.resolve())
            )

        disposition = "attachment" if request is not None and request.query.get("download") == "1" else "inline"
        headers = {
            "Content-Type": "application/pdf",
            "Content-Disposition": f'{disposition}; filename="{download_name(number, matched_issued)}"',
            "Cache-Control": "no-store, private",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        }
        if not await self._hass.async_add_executor_job(
            lambda: filename.resolve().is_relative_to(root.resolve()) and not filename.is_symlink()
        ):
            raise web.HTTPNotFound()
        if not await self._hass.async_add_executor_job(_allowed_file):
            lock = self._hass.data.setdefault(_DOWNLOAD_LOCK, asyncio.Lock())
            try:
                async with lock:
                    if not await self._hass.async_add_executor_job(_allowed_file):
                        if excluded:
                            # Explicit viewing is permitted; never archive an excluded supply.
                            data = await async_fetch_invoice_pdf(matched_coordinator, matched_invoice)
                            return web.Response(body=data, headers=headers)
                        await async_download_invoice(self._hass, matched_coordinator, matched_invoice, archive)
            except ATSInvoiceDownloadError as err:
                raise web.HTTPServiceUnavailable(text=str(err)) from None
        if not await self._hass.async_add_executor_job(_allowed_file):
            raise web.HTTPNotFound()
        return web.FileResponse(filename, headers=headers)



async def _async_download_for(
    hass: HomeAssistant, coordinator, number: str, download_lock: asyncio.Lock, counts: dict[str, int]
) -> None:
    invoices = (coordinator.data or {}).get("invoices") or []

    try:
        archive = await nas_archive(hass)
    except ATSInvoiceDownloadError as err:
        raise HomeAssistantError(str(err)) from None
    if archive is not None:
        allowed = archive_supply_numbers(coordinator, archive)
        invoices = [invoice for invoice in invoices if _supply_code(invoice) in allowed]

    if number:
        selected = [invoice for invoice in invoices if str(invoice.get("No") or "").strip() == number]
        if not selected:
            raise HomeAssistantError("ATS: numero fattura non trovato")
    else:
        selected = [invoice for invoice in invoices if invoice.get("PdfExist") is True]
        if not selected:
            raise HomeAssistantError("ATS: nessuna fattura PDF disponibile")

    saved_count = 0
    skipped_count = 0
    error_count = 0
    async with download_lock:
        for invoice in selected:
            try:
                saved = await async_download_invoice(hass, coordinator, invoice, archive)
            except ATSInvoiceDownloadError as err:
                # The downloader raises only fixed, sanitized diagnostics.
                # Never log a request URL, invoice identifier or traceback.
                _LOGGER.warning("ATS PDF: fattura non scaricata: %s", err)
                error_count += 1
                continue
            if saved:
                saved_count += 1
            else:
                skipped_count += 1

    _LOGGER.info(
        "ATS PDF: salvate=%s, già presenti=%s, errori=%s",
        saved_count, skipped_count, error_count,
    )
    counts["saved"] += saved_count
    counts["present"] += skipped_count
    counts["failed"] += error_count
    if error_count:
        raise HomeAssistantError(
            f"ATS: {error_count} fatture non scaricate. "
            "Ritenta l'azione; i PDF già presenti vengono saltati."
        )


async def _async_download_invoices(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """ats.download_invoices: registered once in async_setup, so automations always find it.

    Before the account is loaded (setup still retrying) it fails with a normal error,
    which continue_on_error can skip, instead of an unknown action.
    Response (optional): {"saved", "present", "failed"}, as in the other utility integrations.
    """
    loaded = hass.data.get(DOMAIN, {})
    entry_id = call.data.get("config_entry_id")
    if entry_id:
        if entry_id not in loaded:
            raise HomeAssistantError("ATS: account non caricato o inesistente")
        coordinators = [loaded[entry_id]]
    else:
        coordinators = list(loaded.values())
    if not coordinators:
        raise HomeAssistantError("ATS: account non ancora caricato, riprova più tardi")
    lock = hass.data.setdefault(_DOWNLOAD_LOCK, asyncio.Lock())
    number = str(call.data.get("invoice_number") or "").strip()
    counts = {"saved": 0, "present": 0, "failed": 0}
    for coordinator in coordinators:
        await _async_download_for(hass, coordinator, number, lock, counts)
    return counts


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    # Called once per HA process (unlike async_setup_entry on config reload).
    # The Lovelace card is bundled with ATS; no /config/www copy is required.
    await async_register_card(hass, CARD_URL_PATH, _CARD_FILE, "/ats_static/pdfjs")
    hass.http.register_view(ATSInvoicePDFView(hass))

    async def _handle_download(call: ServiceCall) -> ServiceResponse:
        return await _async_download_invoices(hass, call)

    hass.services.async_register(
        DOMAIN,
        "download_invoices",
        _handle_download,
        schema=vol.Schema({
            vol.Optional("config_entry_id"): cv.string,
            vol.Optional("invoice_number"): cv.string,
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True



async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = {**entry.data, **entry.options}
    base_url = data[CONF_BASE_URL].rstrip("/")
    # Paths are optional in automatic mode: they are discovered after login.
    supply_path = (data.get(CONF_SUPPLY_PATH) or "").strip()
    invoice_path = (data.get(CONF_INVOICE_PATH) or "").strip()
    reading_path = (data.get(CONF_READING_PATH) or "").strip()
    cookie = data.get(CONF_COOKIE, "").strip()
    scan_minutes = int(data.get(ATS_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))

    # Credentials are stored in this instance's config entry, not in a
    # global secrets.yaml that would incorrectly be shared across accounts.
    # Always read credentials from entry.data. Options are only for
    # polling and API paths, so a reauthentication cannot be shadowed.
    username = entry.data.get(CONF_USERNAME)
    password = entry.data.get(CONF_PASSWORD)
    if entry.unique_id == _LEGACY_UNIQUE_ID and isinstance(username, str) and username.strip():
        # Up to 0.4.x the unique ID was fixed: one ATS account per HA. Now it is the username.
        hass.config_entries.async_update_entry(entry, unique_id=username.strip().lower())
    if not (
        isinstance(username, str)
        and username.strip()
        and isinstance(password, str)
        and password
    ):
        username = password = None
    else:
        username = username.strip()

    coordinator = ATSCoordinator(
        hass=hass,
        base_url=base_url,
        supply_path=supply_path,
        invoice_path=invoice_path,
        reading_path=reading_path,
        cookie=cookie,
        update_interval=timedelta(minutes=scan_minutes),
        username=username,
        password=password,
        config_entry=entry,
    )
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryAuthFailed:
        await coordinator.async_shutdown()
        raise
    except Exception:
        # A first-refresh failure can happen repeatedly after HTTP 401.
        # Release the ClientSession before Home Assistant retries setup.
        await coordinator.async_shutdown()
        raise ConfigEntryNotReady(
            "ATS: impossibile completare il primo aggiornamento; "
            "controlla accesso e percorsi API"
        ) from None

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_setup_deprecation_checks(hass, entry)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True

async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id, None)
        if coordinator is not None:
            await coordinator.async_shutdown()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Last ATS account removed: drop the dashboard resource of the bundled card."""
    for issue in (f"legacy_options_{entry.entry_id}", f"deprecated_sensors_{entry.entry_id}"):
        ir.async_delete_issue(hass, DOMAIN, issue)
    if not any(
        other.entry_id != entry.entry_id for other in hass.config_entries.async_entries(DOMAIN)
    ):
        await async_unregister_card(hass, CARD_URL_PATH)
