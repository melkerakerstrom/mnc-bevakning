# M.N.C. Bevakning

Bevakningsapp för strategin **M.N.C. Motvikt**. Den skannar alla S&P 500-aktier varannan minut under den amerikanska
handelsdagen, färgkodar köpläget, ger köp- och säljinstruktioner med take profit och stop loss per risknivå och skickar
notiser till iPhone.

**Appen:** https://melkerakerstrom.github.io/mnc-bevakning/

## Installera på iPhone (iOS 16.4 eller senare)

1. Öppna länken ovan i **Safari**.
2. Tryck på dela-knappen (fyrkanten med pil uppåt) och välj **Lägg till på hemskärmen**.
3. Öppna appen från hemskärmen och skriv in **familjekoden** (fyra grupper med fyra bokstäver).
4. Gå till **Inställningar**, välj risknivå och skriv in ditt kapital i kronor.
5. Tryck **Slå på notiser** och svara **Tillåt**. Notiser fungerar bara när appen är öppnad från hemskärmen.

Färgerna: **grön** = köp nu, **ljusgrön** = nära köp, **gul** = bevaka, **röd** = avvakta (inte sälj).

## Så fungerar det

```
GitHub Actions (varje timme 13–21 UTC, mån–fre)
  └─ motor/kor.py loop: hämtar kurser (Yahoo, siffror) → signaler → beslut per risknivå → krypterar
       └─ grenen "data": senaste.json (krypterad), tillstand.json (krypterad), status.json
            └─ appen (docs/, GitHub Pages) hämtar och dekrypterar med familjekoden i telefonen
Web Push (VAPID) → notiser vid köp/sälj, stop loss och byte av marknadsläge
```

- **Beslutsfönster:** 30–10 minuter före stängning (21:30–21:50 svensk tid en vanlig dag, 18:30–18:50 på halvdagar).
  Besluten låses då och bokförs på officiell stängningskurs, så modellportföljen är exakt det appen sa åt dig att göra.
- **Order:** köp och sälj som stängningsorder (MOC) hos Interactive Brokers, senast 15:50 New York-tid.
- **Kryptering:** AES-256-GCM med nyckel från familjekoden (PBKDF2-SHA256, 210 000 varv). Koden och signalerna är
  publika bara i krypterad form; koden finns aldrig i repot.
- **Notisregistrering:** telefonen skickar sin push-adress krypterad via ntfy.sh, motorn hämtar den.
- **Realtid (valfritt):** med en egen gratis Finnhub-nyckel (Inställningar) uppdateras köpläget i appen sekund för
  sekund för upp till 50 aktier. Annars uppdateras kurserna varannan minut.

## Risknivåer

Kalibrerade med backtest på överlevnadsfria S&P 500 2000–2026 (se `config/risknivaer.json`, reglerna i
`motor/regler_app.py`). Nivå 3 är Motvikt exakt som den förregistrerades.

| Nivå | Namn | Per affär | Platser | Bara rörliga aktier (vol > 60 %) | Indexfond | Investerat högst |
|---|---|---|---|---|---|---|
| 1 | Försiktig | 5 % | 10 | ja | 0,5× | 100 % |
| 2 | Lugn | 5 % | 15 | ja | 0,5× | 100 % |
| 3 | Standard | 10 % | 10 | nej | 1× | 100 % |
| 4 | Offensiv | 10 % | 15 | ja | 1,5× | 100 % |
| 5 | Aggressiv | 10 % | 15 | ja | 1× | 150 % |

Per affär skalas ned när S&P 500 är mer volatilt än nivåns mål. Stop loss på alla nivåer: sälj på stängningen om
aktien stänger på eller under köpkurs − 4 × ATR(14). Take profit: första stängning över föregående dags högsta.
Tidsgräns: 10 handelsdagar. Hävstång per affär: ingen (inget kvalitetsmått klarade testet).

## Hemlighet (Settings → Secrets and variables → Actions)

| Namn | Innehåll |
|---|---|
| `MNC_FAMILJEKOD` | Familjekoden (samma som skrivs in i appen) |

Notisnyckeln (VAPID) härleds ur familjekoden (`motor/krypto.py: vapid_fran_kod`); den publika delen står i
`docs/config.js` och `config/app.json`. En egen nyckel kan ges i hemligheten `MNC_VAPID_PRIVATE`.

Byt inte familjekod utan att samtidigt kryptera om `tillstand.json` och `senaste.json` på grenen `data` med den nya
koden och uppdatera den publika notisnyckeln (`motor/krypto.py`). Alla telefoner måste då slå på notiser igen.

## Köra lokalt

```bash
pip install -r requirements.txt
python -m motor.kor init --papper <mapp med positioner.csv och nav.csv>   # startar modellportföljerna
python -m motor.kor skanna                                                # en skanning, skriver lokal/ut/
python -m motor.kor skanna --tid 2026-12-17T15:35                         # låtsas att klockan är 15:35 i New York
python verktyg/forhandsvisning.py 2026-12-17T15:35                        # fristående förhandsvisning
python -m motor.kor ratta --fran 2026-12-23 --orsak "..."                 # gör om bokföringen efter ett datafel
```

**Datakontroll:** saknas en handelsdag i Yahoos dagsdata (hände 22 dec 2026) fylls den med dagsstaplar byggda av
timdata. Går det inte bokförs dagen inte förrän datan finns, så att inget säljs på fel nivå.

**Regelversioner:** `config/regelversion.json` anger vilka regler som gäller. När versionen byts får varje nivå en ny
rad i sin regelhistorik från och med nästa bokförda dag. Tidigare dagar och affärer behåller sin version och räknas
aldrig om; appen visar regelbytet som en streckad linje i graferna.

Filer: `motor/` (yahoo, regler, signaler, regler_app, risk, portfolj, notiser, krypto, kor), `docs/` (appen),
`config/` (strategi, risknivåer, statistik, börskalender 2026–2028, S&P 500-historik för kärnan), `verktyg/`.

Kurser: Yahoo Finance (siffror, ca 0–2 minuters fördröjning). Signaler och råd: M.N.C:s egna regler och backtester.
Inte personlig finansiell rådgivning; historisk avkastning är ingen garanti.
