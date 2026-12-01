"""Resolve the optional NAS invoice archive without falling back on a disconnected mount."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

_SHARE = Path("/share")


class InvoiceArchiveUnavailable(Exception):
    """The configured archive cannot be used."""


@dataclass(frozen=True)
class InvoiceArchive:
    root: Path
    domain: str
    supplies: frozenset[str] | None = None
    existing: dict[str, str] = field(default_factory=dict)

    def filename(self, relative: str) -> Path:
        name = self.existing.get(relative, relative)
        path = self.root / name
        try:
            if (self.root / ".ha-invoice-archive").read_text(encoding="utf-8").strip() != self.domain:
                raise ValueError
            if not path.resolve().is_relative_to(self.root):
                raise ValueError
        except (OSError, RuntimeError, ValueError) as err:
            raise InvoiceArchiveUnavailable(
                "Archivio NAS delle fatture non disponibile o percorso non valido"
            ) from err
        return path


def load_invoice_archive(config_file: Path, domain: str) -> InvoiceArchive | None:
    """Return None only when the NAS destination was never configured for this integration."""
    try:
        try:
            settings = json.loads(config_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if not isinstance(settings, dict):
            raise ValueError
        if domain not in settings:
            return None
        options = settings[domain]
        if not isinstance(options, dict) or not isinstance(options.get("root"), str):
            raise ValueError
        root = Path(options["root"]).resolve(strict=True)
        if root == _SHARE or not root.is_relative_to(_SHARE):
            raise ValueError
        if (root / ".ha-invoice-archive").read_text(encoding="utf-8").strip() != domain:
            raise ValueError
        supplies = options.get("supplies")
        if domain == "ats" and (
            not isinstance(supplies, list)
            or not supplies
            or not all(isinstance(supply, str) and supply for supply in supplies)
        ):
            raise ValueError
        try:
            existing = json.loads((root / ".ha-invoice-index.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            existing = {}
        if not isinstance(existing, dict) or not all(isinstance(name, str) for name in existing.values()):
            raise ValueError
        return InvoiceArchive(root, domain, frozenset(supplies) if domain == "ats" else None, existing)
    except (OSError, RuntimeError, ValueError) as err:
        raise InvoiceArchiveUnavailable(
            "Archivio NAS delle fatture non disponibile o configurazione non valida"
        ) from err
