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

## Risknivåer (Motvikt 2.0, från 28 dec 2026)

Förregistrerade och testade av strategitråden på överlevnadsfria S&P 500 2000–2026 (inställt på 2000–2014, kontroll
2015–2026). Reglerna i `motor/regler_v2.py` (kopieras oförändrad), nyckeltal och kurvor i `config/risknivaer.json`
(byggs av `verktyg/bygg_risk.py` ur `strategi/v2/data`).

Varje köpsignal får en **säkerhetspoäng** 0–100 ur aktiens 20-dagars volatilitet, ATR i procent av kursen och IBS.
Högst poäng köps först (lika poäng: slump med datum som frö). Vikt = platsvikt × min(1, volmål / S&P 500:s 20d-vol) ×
storleksfaktor, där storleksfaktor = clip(1 + λ·(poäng − 50)/50, 0,25, 1 + λ). Under nivåns lägsta poäng köps inget.

| Nivå | Namn | Per affär | Platser | Lägsta poäng | Indexfond | Investerat högst | Per år / sämst 2000–2026 | Per år / sämst efter 2015 |
|---|---|---|---|---|---|---|---|---|
| 1 | Försiktig | 5 % | 20 | 50 | 1× | 100 % | 13 % / -22 % | 13 % / -22 % |
| 2 | Lugn | 5 % (bra upp till 10 %) | 10 | 0 | 1× | 100 % | 18 % / -32 % | 16 % / -32 % |
| 3 | Standard | 10 % (bra upp till 15 %) | 10 | 30 | 1× | 150 % | 23 % / -41 % | 20 % / -41 % |
| 4 | Offensiv | 15 % (bra upp till 22,5 %) | 10 | 30 | 1× | 100 % | 25 % / -53 % | 19 % / -53 % |
| 5 | Aggressiv | 15 % (bra upp till 30 %) | 20 | 30 | 1× | 100 % | 25 % / -56 % | 17 % / -56 % |

Bara nivå 3 lånar (aktier + indexfond upp till 150 %, lån till kassaränta + 1,5 %). Nivå 4 och 5 har inget volmål.
Nivå 4 och 5 gav mest före 2015 men mindre än nivå 3 efter 2015, med större fall; appen säger det. Stop loss på alla
nivåer: sälj på stängningen om aktien stänger på eller under köpkurs − 4 × ATR(14). Take profit: första stängning
över föregående dags högsta. Tidsgräns: 10 handelsdagar.

Motvikt 1.0 (`motor/regler_app.py`: slumpad turordning, rörlighetskrav på nivå 1, 2, 4, 5, ingen storleksfaktor)
gällde 17–27 dec 2026 och finns kvar för bokföringen av de dagarna.

**Mönster i appen:** menyn har fyra flikar (Idag, Köpläge, Portföljer, Inställningar).
Varje flik öppnar alltid sin huvudvy. En flik kan ha undervyer som väljs med samma växel högst upp
(`UNDERVY` i `docs/app.js`): Köpläge → Motvikt / Rekommendationer, Portföljer → Modellportföljer / Ferrarimålet,
Inställningar → Inställningar / Testade strategier. Varje vy börjar med rubrik I och har numrerade avsnitt (I, II, III …)
med kort under. Undervyer har egna adresser (`#rekommendationer`, `#ferrari`, `#testat`) så att länkar landar rätt. Nya
delar följer samma mönster. Besked, siffror, risk och
stämplar står alltid framme. All förklarande text ligger i utfällbara rader med pil (`las()` i `docs/app.js`, klassen
`utf`), ofta samlade i ett kort (`grupp`) som i iPhones inställningar. Systemtypsnittet används för text och serif bara
för rubriker och stora tal.

**Rekommendationer:** under Köpläge finns en växel till Granskarens aktielistor (`motor/rekommendationer.py`, regler i
`config/rek_*`). Den granskar runt 1 500 aktier på nio börser i Norden och Europa och ger tre listor: Långsiktigt,
Mellannivå och Raketer, var och en med stämpel (höll / delvis bevisad), dom, chans och risk, köp, behåll och klara,
hur sållningen gick och hur listan gått sedan start. Från version 1.2 har varje aktie en köpsignal (Köp nu, Köporder,
Vänta eller För sent), ett ingångspris med köpzon (bra pris, betala högst, avstå under), hur länge man äger den, en
säljdag med tre krav för att behålla längre, nödbroms och ett säkerhetsbetyg 0–100 (Hög, Medel, Låg). Varje aktie
öppnas i ett blad med beslutet, en knapp till aktien hos Avanza, köpzonen, planen i ordning, säkerheten, säljdagen,
varför, chansen, risk 1–5 och kontrollerna. Avsnittet "Så handlar du" förklarar signalerna och visar hur väl
säkerhetsbetyget stämde i provet. Från version 1.3 har varje köpbar aktie en räknad avkastning till första säljdagen
(börsens vanliga uppgång plus listans försprång plus en liten justering för kursens styrka och bolagets siffror). Listraden
visar snittet och tiden, bladet visar snittet stort med spannet där åtta av tio hamnar (stapel med noll markerad), hur många
av tio som slutar med förlust, delarna som bygger upp siffran och vad 10 000 kr blir. Siffran visas aldrig utan spann eller
förlustchans och kallas räknat snitt, aldrig mål. Avsnittet "Förväntad avkastning" visar hur räkningen höll på åtta börser
som inte användes när den togs fram. Köpta aktier behåller siffran från köpdagen. Listorna är egna beräkningar på kurser och rapportsiffror och påverkar aldrig Motvikt eller
modellportföljerna. Motorn kör dem en gång per svensk handelsdag efter 18.15 i en egen process under loopen
(`python -m motor.kor rek`, reserv i kvällens registreringskörning). Den skriver krypterade `rek.json` och
`rek_tillstand.json` samt `rek_status.json` på datagrenen; vid fel står gårdagens listor kvar. Växeln visas först när
`rek.json` finns.

**Mina aktier (eget konto):** under Portföljer finns "Mina aktier". Man skapar ett konto med namn och e-post, och
lägger in köp och köporder (aktie från Rekommendationer, antal, kurs) direkt eller med "Jag har köpt" i aktiens blad.
Kontot ligger i telefonen och får en egen kod. Appen skickar kontot till bevakningen via brevlådan på ntfy.sh,
krypterat med bevakningens publika nyckel (ECDH P-256 + AES-GCM, `konto` i `docs/config.js`) och med ett bevis
krypterat med familjekoden. Bevakningen (`motor/konton.py`) sparar kontona i krypterade `konton.json`, räknar besked
per innehav och köporder efter kvällens listor, skickar push och mejl när ett besked ändras, och skriver varje persons
fil `konto/<id>.json` krypterad med personens egen nyckel. Med koden går kontot att hämta till en ny telefon. Mejl
skickas från en egen adress när hemligheten `MNC_MEJL` ("adress app-lösenord") finns, annars bara push. Nivåer som
räknas på personens egen köpkurs (säljtrigger, nödbroms) kommer från motorn, aldrig från appen. Från Granskaren 1.4 räknar motorn beskeden med
`R.innehav_besked` och `R.order_besked` (egen köpkurs och köpdag, mål för Mellannivå och Raketer, golv, nödbroms,
säljdag och förlängning) och notiserna skickas en gång per `handelse`. Innehavets `antal` är det ursprungliga köpet;
sålda aktier samlas i `halv_sald`. Köpnotiser skickas bara för `toppval`. Från 1.5 är målet en signal, inte en
försäljning: när det nås (`lage: mal`) väljer personen Skydda vinsten (`vid_mal.val = golv`), Behåll hela vägen
(`plan`) eller Ta vinsten (sälj allt), och valet skickas med innehavet. Från 1.6 visar Rekommendationer börsens skick
(`laget[].lage`, `borslage`) som en diskret rad högst upp. Det är en bakgrund: inga köp stoppas och ingen notis skickas
när skicket byter. När börsen inte är stark visas `sakerhet.insats_lugn` som ett råd under Hur mycket.

**Ferrarimålet:** under Portföljer finns en växel till Ferrarimålet, som räknar hur länge det tar tills kapitalet räcker
till en begagnad Ferrari 812 Superfast. Strategiernas backtestade månader (aug 2001–dec 2026) räknas om till kronor med
dollarkursen, och 2 000 framtider dras i block om i snitt ett år (samma dragning för alla strategier). Svaret visas som ett
spann: med tur (var tionde framtid), troligast och med otur. Man väljer startkapital, månadssparande, bilpris,
prisändring per år, ISK-skatt och hur stor del av strategins försprång mot index som håller (hela, halva eller inget;
halva är förvalt). Bilpriset och dollarkursen ligger i `docs/mal/ferrari.json`, byggd av `python verktyg/bygg_ferrari.py`
från annonserna i `config/ferrari.json` (avlästa för hand med länk och datum) och växelkurser från Yahoo.

**Testade strategier:** under Inställningar finns en växel till ett nedtonat arkiv med strategier som testats men inte
används (i dag tvillingaktier i Stockholm, som inte höll), med Motvikt överst som strategin som används. Sidorna byggs i sina egna trådar och läggs in med
`MNC_FAMILJEKOD=… python verktyg/bygg_testat.py`, som kopierar sidan till `docs/testat/<id>/`, märker den överst och
krypterar dess datafiler med familjekoden (repot är publikt). `docs/testat/testat.json` listar dem med nyckeltal.

**Drift och larm (27 dec 2026):** `motor/halsa.py` bedömer varje körning: kursdata som saknas för aktier vi äger eller
för SPY/VIX, bokföring som ligger efter, kurser som inte kommer fram, rekommendationer som inte räknats 21:30. Varningarna
står i `senaste.json` (`halsa`) och visas överst på Idag; de viktiga skickas som notis en gång per dag. Uteblir loopen
helt bokför registrera-körningen dagen i efterhand (`reservbokfor`) och säger till. Appen räknar själv ut när bevakningen
senast borde ha hörts av, eftersom en körning som aldrig startar inte kan larma om sig själv.

**Facit (från 28 dec 2026):** `motor/facit.py` skriver `facit.json` efter dagens körning: Motvikt per nivå, alla köpta
rekommendationer (10 000 kr per råd, tidsviktat), "hälften var" (50 % Motvikt nivå 3, 25 % Raketer, 25 % Mellannivå enligt
`config/ihop.json`) och två indexfonder (URTH och SPY i kronor), allt från samma startdag, i kronor och efter
avgifterna hos varje mäklare. Startdagen står i `config/app.json` (`facit_start`).

**Avgifter:** `docs/avgifter.json` har courtage och valutaväxling för Avanza, Nordnet och Interactive Brokers per
marknad. Samma räkning finns i `motor/avgifter.py` (facit) och i appen (vad som blir kvar av varje affär, valt under
Inställningar → Mäklare och avgifter).

**Datakontroll:** saknas en handelsdag i Yahoos dagsdata (hände 22 dec 2026) fylls den med dagsstaplar byggda av
timdata. Går det inte bokförs dagen inte förrän datan finns, så att inget säljs på fel nivå.

**Regelversioner:** `config/regelversion.json` listar versionerna med datum; regeln för en handelsdag väljs på datum
(`risk.ver`). Första handelsdagen med en ny version får varje nivå en ny rad i sin regelhistorik. Tidigare dagar och affärer behåller sin version och räknas
aldrig om; appen visar regelbytet som en streckad linje i graferna.

Filer: `motor/` (yahoo, regler, signaler, regler_app, regler_v2, risk, portfolj, notiser, krypto, kor, halsa, facit, avgifter), `docs/` (appen),
`config/` (strategi, risknivåer, statistik, börskalender 2026–2028, S&P 500-historik för kärnan), `verktyg/`.

Kurser: Yahoo Finance (siffror, ca 0–2 minuters fördröjning). Signaler och råd: M.N.C:s egna regler och backtester.
Inte personlig finansiell rådgivning; historisk avkastning är ingen garanti.
