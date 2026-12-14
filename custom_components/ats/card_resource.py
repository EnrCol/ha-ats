"""Bundled Lovelace card: static path, versioned dashboard resource, cleanup on removal.

Shared verbatim by the utility integrations (ATS, Contarina, MyTIM): keep the copies identical.
The resource version is a hash of the card file, so a release never needs a hand-edited version
and browsers reload the card exactly when it changes.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.components.lovelace.resources import ResourceStorageCollection
from homeassistant.core import HomeAssistant


def _storage_resources(hass: HomeAssistant) -> ResourceStorageCollection | None:
    lovelace_data = hass.data.get(LOVELACE_DATA)
    resources = lovelace_data.resources if lovelace_data else None
    return resources if isinstance(resources, ResourceStorageCollection) else None


async def async_register_card(hass: HomeAssistant, url_path: str, card_file: Path, pdfjs_url: str) -> None:
    """Serve the card and the bundled pdf.js and make every dashboard load the card."""
    content = await hass.async_add_executor_job(card_file.read_bytes)
    version = hashlib.sha256(content).hexdigest()[:8]
    await hass.http.async_register_static_paths([
        StaticPathConfig(url_path, str(card_file), False),
        # Bundled pdf.js (versioned URL, immutable content): cacheable, no CDN.
        StaticPathConfig(pdfjs_url, str(card_file.parent / "pdfjs"), True),
    ])
    card_url = f"{url_path}?v={version}"
    resources = _storage_resources(hass)
    if resources is None:
        # YAML resource mode cannot be written through the storage collection.
        add_extra_js_url(hass, card_url)
        return
    await resources.async_get_info()
    existing = next(
        (item for item in resources.async_items() if (item.get("url") or "").split("?")[0] == url_path),
        None,
    )
    if existing is None:
        await resources.async_create_item({"res_type": "module", "url": card_url})
    elif existing.get("url") != card_url or existing.get("type") != "module":
        await resources.async_update_item(existing["id"], {"res_type": "module", "url": card_url})


async def async_unregister_card(hass: HomeAssistant, url_path: str) -> None:
    """Remove the dashboard resource when the last entry of the integration is removed."""
    resources = _storage_resources(hass)
    if resources is None:
        return
    await resources.async_get_info()
    for item in list(resources.async_items()):
        if (item.get("url") or "").split("?")[0] == url_path:
            await resources.async_delete_item(item["id"])
