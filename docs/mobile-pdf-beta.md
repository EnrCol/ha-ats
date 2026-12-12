# 0.4.5: download PDF da smartphone (collaudato come beta 0.4.5b3)

- Apri PDF: visualizzatore interno PDF.js locale.
- Scarica PDF: URL firmato HA valido 120 secondi, stessa origine, risposta attachment e nome originale.
- Blob interno soltanto se la firma non è disponibile; eliminato il terzo pulsante dopo il collaudo Android.
- Nessun PDF pubblico; controlli backend invariati. Nessun download automatico durante il polling.
- Testare app Companion e browser via Wi-Fi e rete mobile, indicando metodo di accesso, OS/app, pulsante ed errore. Non condividere URL firmati o bollette.
- Rollback: reinstallare la release stabile in HACS, riavviare HA e ricaricare il frontend.
- ATS: recupero su richiesta del PDF mancante, archiviazione normale per utenze ammesse, nessun salvataggio per utenze escluse dal NAS.

## b3

Nomi leggibili e ordinabili cronologicamente; archivio locale per utenza e anno. I file storici restano leggibili senza rinomina o nuovo download. Struttura NAS e mapping invariati.
