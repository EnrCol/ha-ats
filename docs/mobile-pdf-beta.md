# Beta 0.4.5b1: download PDF da smartphone

- Scarica PDF: URL firmato da Home Assistant, valido 120 secondi, stessa origine e risposta attachment.
- Download alternativo: percorso precedente con blob autenticato, per confronto e fallback.
- Apri PDF: visualizzatore interno PDF.js locale, nessuna richiesta a CDN.
- Errori API più leggibili, timeout di recupero 60 secondi. Nessun PDF pubblico; controlli del backend invariati.
- Testare app Companion e browser da Wi-Fi e rete mobile, indicando metodo di accesso, OS/app, pulsante usato ed eventuale errore. Non condividere URL firmati o bollette.
- Rollback: reinstallare la release stabile precedente dal Marketplace/HACS, riavviare HA e ricaricare il frontend.
