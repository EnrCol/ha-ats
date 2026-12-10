"""Authenticated invoice HTTP view safety and clean-install integration checks."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

from aiohttp import web
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components"))
import ats
from ats import card_resource, invoice_download


import hashlib

CARD_URL = "/ats_static/invoice-history-card.js?v=" + hashlib.sha256(
    (Path(__file__).resolve().parents[1] / "custom_components/ats/www/invoice-history-card.js").read_bytes()
).hexdigest()[:8]


async def _executor(func, *args):
    return func(*args)


class FakeServices:
    def __init__(self):
        self.registered = {}

    def async_register(self, domain, service, handler, schema=None, supports_response=None):
        self.registered[(domain, service)] = handler


class FakeHass:
    def __init__(self, invoices, config_path):
        self.config = SimpleNamespace(path=config_path.joinpath)
        supplies = [
            {"Active": True, "POD": "HOUSE_POD", "SupplyNo": "SUPPLY_1"},
            {"Active": False, "POD": "HOUSE_POD", "SupplyNo": "OLD"},
        ]
        self.data = {"ats": {"test_entry": SimpleNamespace(data={"invoices": invoices, "supplies": supplies})}}

    async def async_add_executor_job(self, func, *args):
        return func(*args)


def invoice(number="INV_1", year=2026, *, pdf_exist=True):
    return {
        "No": number,
        "SupplyNo": ["SUPPLY_1"],
        "EmissionDate": f"{year}-05-19T00:00:00",
        "PdfExist": pdf_exist,
    }


@pytest.mark.asyncio
async def test_pdf_endpoint_accepts_only_known_pdf_in_private_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(ats, "_PDF_ROOT", tmp_path)
    monkeypatch.setattr(invoice_download, "_PDF_ROOT", tmp_path)
    dest = tmp_path / "2026" / "INV_1.pdf"
    dest.parent.mkdir()
    dest.write_bytes(b"%PDF-1.7 TEST")

    view = ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path))
    assert view.requires_auth is True
    response = await view.get(None, "2026", "INV_1")
    assert isinstance(response, web.FileResponse)
    assert response._path == dest
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.headers["Cache-Control"] == "no-store, private"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Disposition"].startswith("inline;")
    response = await view.get(SimpleNamespace(query={"download": "1"}), "2026", "INV_1")
    assert response.headers["Content-Disposition"] == 'attachment; filename="2026-05-19-bolletta-acqua-ats-INV_1.pdf"'
    assert response.headers["Referrer-Policy"] == "no-referrer"


@pytest.mark.asyncio
async def test_pdf_endpoint_rejects_unknown_invoice_and_wrong_year(tmp_path, monkeypatch):
    monkeypatch.setattr(ats, "_PDF_ROOT", tmp_path)
    monkeypatch.setattr(invoice_download, "_PDF_ROOT", tmp_path)
    (tmp_path / "2026").mkdir()
    (tmp_path / "2026" / "INV_1.pdf").write_bytes(b"%PDF-1.7 TEST")
    view = ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path))

    for year, number in (
        ("2026", "OTHER"),
        ("2025", "INV_1"),
        ("2026", "../INV_1"),
        ("not-year", "INV_1"),
        ("2026", "INV_1.pdf"),
    ):
        with pytest.raises(web.HTTPNotFound):
            await view.get(None, year, number)


@pytest.mark.asyncio
async def test_pdf_endpoint_fetches_missing_local_file_once(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    from ats import invoice_download
    monkeypatch.setattr(ats, "_PDF_ROOT", tmp_path)
    monkeypatch.setattr(invoice_download, "_PDF_ROOT", tmp_path)
    fetch = AsyncMock(return_value=b"%PDF-1.7 TEST")
    monkeypatch.setattr(invoice_download, "_fetch_pdf", fetch)
    view = ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path))
    next(iter(view._hass.data["ats"].values())).uses_credentials = False
    for _ in range(2):
        response = await view.get(None, "2026", "INV_1")
        assert isinstance(response, web.FileResponse)
    assert fetch.await_count == 1
    assert (tmp_path / "SUPPLY_1" / "2026" / "2026-05-19-bolletta-acqua-ats-INV_1.pdf").read_bytes() == b"%PDF-1.7 TEST"


@pytest.mark.asyncio
async def test_pdf_endpoint_rejects_portal_pdf_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(ats, "_PDF_ROOT", tmp_path)
    monkeypatch.setattr(invoice_download, "_PDF_ROOT", tmp_path)
    (tmp_path / "2026").mkdir()
    (tmp_path / "2026" / "INV_1.pdf").write_bytes(b"%PDF-1.7 TEST")
    view = ats.ATSInvoicePDFView(FakeHass([invoice(pdf_exist=False)], tmp_path))
    with pytest.raises(web.HTTPNotFound):
        await view.get(None, "2026", "INV_1")



@pytest.mark.asyncio
async def test_clean_install_registers_lovelace_resource():
    from unittest.mock import AsyncMock, create_autospec
    paths = []
    views = []
    fallback = []

    class HTTP:
        async def async_register_static_paths(self, cfg):
            paths.extend(cfg)
        def register_view(self, item):
            views.append(item)

    collection = create_autospec(card_resource.ResourceStorageCollection, instance=True)
    collection.async_get_info = AsyncMock(return_value={"resources": 0})
    collection.async_items.return_value = []
    collection.async_create_item = AsyncMock(return_value={"id": "resource1"})
    hass = SimpleNamespace(
        http=HTTP(), services=FakeServices(), async_add_executor_job=_executor, data={card_resource.LOVELACE_DATA: SimpleNamespace(resources=collection)}
    )
    original = card_resource.add_extra_js_url
    card_resource.add_extra_js_url = lambda hass, url: fallback.append(url)
    try:
        assert await ats.async_setup(hass, {})
    finally:
        card_resource.add_extra_js_url = original

    collection.async_create_item.assert_awaited_once_with({
        "res_type": "module",
        "url": CARD_URL,
    })
    assert not fallback
    assert len(paths) == 2
    assert paths[1].url_path == "/ats_static/pdfjs"
    assert (Path(paths[1].path) / "pdf.min.mjs").is_file()
    assert paths[0].url_path == "/ats_static/invoice-history-card.js"
    assert Path(paths[0].path).is_file()
    assert isinstance(views[0], ats.ATSInvoicePDFView)


@pytest.mark.asyncio
async def test_lovelace_resource_idempotent():
    from unittest.mock import AsyncMock, create_autospec
    class HTTP:
        async def async_register_static_paths(self, paths):
            pass
        def register_view(self, view):
            pass
    collection = create_autospec(card_resource.ResourceStorageCollection, instance=True)
    collection.async_get_info = AsyncMock(return_value={"resources": 1})
    collection.async_items.return_value = [{
        "id": "same", "type": "module",
        "url": CARD_URL,
    }]
    collection.async_create_item = AsyncMock()
    hass = SimpleNamespace(
        http=HTTP(), services=FakeServices(), async_add_executor_job=_executor, data={card_resource.LOVELACE_DATA: SimpleNamespace(resources=collection)}
    )
    assert await ats.async_setup(hass, {})
    collection.async_create_item.assert_not_awaited()
    collection.async_update_item.assert_not_awaited()


@pytest.mark.asyncio
async def test_lovelace_resource_updated_on_version_upgrade():
    from unittest.mock import AsyncMock, create_autospec

    class HTTP:
        async def async_register_static_paths(self, paths):
            pass
        def register_view(self, view):
            pass

    collection = create_autospec(card_resource.ResourceStorageCollection, instance=True)
    collection.async_get_info = AsyncMock(return_value={"resources": 1})
    collection.async_items.return_value = [{
        "id": "existing-resource",
        "type": "module",
        "url": "/ats_static/invoice-history-card.js?v=0.4.0b7",
    }]
    collection.async_create_item = AsyncMock()
    collection.async_update_item = AsyncMock()
    hass = SimpleNamespace(
        http=HTTP(), services=FakeServices(), async_add_executor_job=_executor, data={card_resource.LOVELACE_DATA: SimpleNamespace(resources=collection)}
    )
    assert await ats.async_setup(hass, {})
    collection.async_create_item.assert_not_awaited()
    collection.async_update_item.assert_awaited_once_with(
        "existing-resource", {
            "res_type": "module",
            "url": CARD_URL,
        }
    )


@pytest.mark.asyncio
async def test_yaml_lovelace_fallback_registers_frontend_module():
    class HTTP:
        async def async_register_static_paths(self, paths):
            pass
        def register_view(self, view):
            pass
    hass = SimpleNamespace(
        http=HTTP(), services=FakeServices(), async_add_executor_job=_executor, data={card_resource.LOVELACE_DATA: SimpleNamespace(resources=object())}
    )
    urls = []
    original = card_resource.add_extra_js_url
    card_resource.add_extra_js_url = lambda hass, url: urls.append(url)
    try:
        assert await ats.async_setup(hass, {})
    finally:
        card_resource.add_extra_js_url = original
    assert urls == [CARD_URL]


@pytest.mark.asyncio
async def test_invoice_uses_nas_alias_only_for_configured_supply(tmp_path, monkeypatch):
    from ats import invoice_archive

    share = tmp_path / "share"
    root = share / "Utenze" / "ATS"
    root.mkdir(parents=True)
    (root / ".ha-invoice-archive").write_text("ats\n")
    (root / ".ha-invoice-index.json").write_text('{"2026/INV_1.pdf":"storica.pdf"}')
    existing = root / "storica.pdf"
    existing.write_bytes(b"%PDF-1.7 TEST")
    settings = tmp_path / "archivio_bollette.json"
    settings.write_text(json.dumps({"ats": {"root": str(root), "supplies": ["HOUSE_POD"]}}))
    monkeypatch.setattr(invoice_archive, "_SHARE", share)
    monkeypatch.setattr(ats, "_PDF_ROOT", tmp_path / "legacy")
    monkeypatch.setattr(invoice_download, "_PDF_ROOT", tmp_path / "legacy")

    current = ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path))
    response = await current.get(None, "2026", "INV_1")
    assert isinstance(response, web.FileResponse)

    historic = ats.ATSInvoicePDFView(FakeHass([{**invoice(), "SupplyNo": ["OLD"]}], tmp_path))
    from unittest.mock import AsyncMock
    fetch = AsyncMock(return_value=b"%PDF-1.7 HISTORIC")
    monkeypatch.setattr(ats, "async_fetch_invoice_pdf", fetch)
    response = await historic.get(None, "2026", "INV_1")
    assert response.body == b"%PDF-1.7 HISTORIC"
    assert not (tmp_path / "legacy").exists()
    assert fetch.await_count == 1


def test_nas_relative_name_uses_issue_date():
    from datetime import datetime

    from ats.invoice_download import nas_relative_name

    assert (
        nas_relative_name("2026", "61202600830304", datetime(2026, 5, 19))
        == "2026/2026-05-19-bolletta-acqua-ats-61202600830304.pdf"
    )
    assert nas_relative_name("2026", "INV_1", None) == "2026/INV_1.pdf"


async def test_invoice_view_reads_new_nas_name(tmp_path, monkeypatch):
    from ats import invoice_archive

    share = tmp_path / "share"
    root = share / "ATS"
    (root / "2026").mkdir(parents=True)
    (root / ".ha-invoice-archive").write_text("ats\n")
    (root / "2026" / "2026-05-19-bolletta-acqua-ats-INV_1.pdf").write_bytes(b"%PDF-1.7 NEW")
    settings = tmp_path / "archivio_bollette.json"
    settings.write_text(json.dumps({"ats": {"root": str(root), "supplies": ["HOUSE_POD"]}}))
    monkeypatch.setattr(invoice_archive, "_SHARE", share)

    response = await ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path)).get(None, "2026", "INV_1")
    assert isinstance(response, web.FileResponse)
    assert response._path.name == "2026-05-19-bolletta-acqua-ats-INV_1.pdf"


async def test_invoice_view_falls_back_to_legacy_nas_name(tmp_path, monkeypatch):
    from ats import invoice_archive

    share = tmp_path / "share"
    root = share / "ATS"
    (root / "2026").mkdir(parents=True)
    (root / ".ha-invoice-archive").write_text("ats\n")
    (root / "2026" / "INV_1.pdf").write_bytes(b"%PDF-1.7 OLD")
    settings = tmp_path / "archivio_bollette.json"
    settings.write_text(json.dumps({"ats": {"root": str(root), "supplies": ["HOUSE_POD"]}}))
    monkeypatch.setattr(invoice_archive, "_SHARE", share)

    response = await ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path)).get(None, "2026", "INV_1")
    assert response._path.name == "INV_1.pdf"


async def test_download_action_is_registered_once_at_setup_and_fails_cleanly_before_the_account():
    """Registered in async_setup: an automation never meets an unknown action while setup retries."""
    from homeassistant.exceptions import HomeAssistantError

    class HTTP:
        async def async_register_static_paths(self, paths):
            pass

        def register_view(self, view):
            pass

    hass = SimpleNamespace(http=HTTP(), services=FakeServices(), async_add_executor_job=_executor, data={card_resource.LOVELACE_DATA: SimpleNamespace(resources=object())})
    original = card_resource.add_extra_js_url
    card_resource.add_extra_js_url = lambda hass, url: None
    try:
        assert await ats.async_setup(hass, {})
    finally:
        card_resource.add_extra_js_url = original
    handler = hass.services.registered[("ats", "download_invoices")]
    with pytest.raises(HomeAssistantError, match="non ancora caricato"):
        await handler(SimpleNamespace(data={}))

@pytest.mark.asyncio
async def test_native_signed_download_is_authenticated(hass, hass_client_no_auth, hass_access_token, tmp_path, monkeypatch):
    from datetime import timedelta
    from homeassistant.components.http.auth import async_sign_path

    monkeypatch.setattr(ats, "_PDF_ROOT", tmp_path)
    monkeypatch.setattr(invoice_download, "_PDF_ROOT", tmp_path)
    dest = tmp_path / "2026" / "INV_1.pdf"
    dest.parent.mkdir()
    dest.write_bytes(b"%PDF-1.7 TEST")
    from homeassistant.setup import async_setup_component
    assert await async_setup_component(hass, "http", {})
    hass.http.register_view(ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path)))
    refresh = hass.auth.async_validate_access_token(hass_access_token)
    assert refresh is not None
    path = "/api/ats/invoice/2026/INV_1?download=1"
    signed = async_sign_path(hass, path, timedelta(seconds=120), refresh_token_id=refresh.id)
    expired = async_sign_path(hass, path, timedelta(seconds=-1), refresh_token_id=refresh.id)
    client = await hass_client_no_auth()
    assert (await client.get(path)).status == 401
    assert (await client.get(expired)).status == 401
    assert (await client.get(signed.replace("INV_1", "INV_2"))).status == 401
    response = await client.get(signed)
    assert response.status == 200 and await response.read() == b"%PDF-1.7 TEST"
    assert response.headers["Content-Disposition"] == 'attachment; filename="2026-05-19-bolletta-acqua-ats-INV_1.pdf"'
    assert response.headers["Cache-Control"] == "no-store, private"

async def test_missing_nas_pdf_is_archived_once_for_concurrent_requests(tmp_path, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from ats import invoice_archive, invoice_download

    share = tmp_path / "share"
    root = share / "ATS"
    root.mkdir(parents=True)
    (root / ".ha-invoice-archive").write_text("ats")
    (tmp_path / "archivio_bollette.json").write_text(
        json.dumps({"ats": {"root": str(root), "supplies": ["HOUSE_POD"]}})
    )
    monkeypatch.setattr(invoice_archive, "_SHARE", share)
    fetch = AsyncMock(return_value=b"%PDF-1.7 TEST")
    monkeypatch.setattr(invoice_download, "_fetch_pdf", fetch)
    view = ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path))
    next(iter(view._hass.data["ats"].values())).uses_credentials = False
    responses = await asyncio.gather(view.get(None, "2026", "INV_1"), view.get(None, "2026", "INV_1"))
    assert all(isinstance(response, web.FileResponse) for response in responses)
    assert fetch.await_count == 1
    assert (root / "2026" / "2026-05-19-bolletta-acqua-ats-INV_1.pdf").read_bytes() == b"%PDF-1.7 TEST"


async def test_pdf_endpoint_does_not_follow_external_symlink(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    root = tmp_path / "private"
    root.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    (root / "SUPPLY_1").symlink_to(other, target_is_directory=True)
    monkeypatch.setattr(ats, "_PDF_ROOT", root)
    monkeypatch.setattr(invoice_download, "_PDF_ROOT", root)
    fetch = AsyncMock()
    monkeypatch.setattr(ats, "async_download_invoice", fetch)
    view = ats.ATSInvoicePDFView(FakeHass([invoice()], tmp_path))
    with pytest.raises(web.HTTPNotFound):
        await view.get(None, "2026", "INV_1")
    fetch.assert_not_awaited()
