# Italia, adesso

Sito con dati reali sull'Italia che si aggiorna da solo.

- `scripts/fetch.py` scarica i dati da ISTAT, INGV, Energy-Charts, Open-Meteo e Protezione Civile e li salva in `data/`.
- `.github/workflows/aggiorna.yml` lo esegue ogni 30 minuti con GitHub Actions e pubblica il sito su GitHub Pages.
- `index.html` è il sito: legge i file in `data/`.
