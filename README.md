# Boodschappenwijzer

Een Nederlandstalige boodschappenlijst-app voor GitHub Pages. Een dagelijkse GitHub Actions-taak bouwt een compacte, statische JSON-snapshot uit de openbare Checkjebon-dataset; de browser start geen gegevensverversing en deze repository doet geen directe requests naar supermarkten.

## Bron en beperkingen

- Bron: [Checkjebon](https://github.com/supermarkt/checkjebon), bestand `data/supermarkets.json`.
- Bronvermelding: **Bron: Checkjebon** — [checkjebon.nl](https://checkjebon.nl/).
- Checkjebon beschrijft de productprijsdata als herbruikbaar. De repository heeft een MIT-licentie, maar een afzonderlijke licentie voor het databestand is niet vastgesteld; de bron wordt daarom expliciet vermeld.
- De bron bevat productnaam, prijs en soms een verpakkingsgrootte, maar geen individuele prijswaarnemingsdatum. De import bewaart zulke prijzen met `priceObservationDate: null` en `priceStatus: "undated"`; ze tellen wel mee in de prijsvergelijking. Dit bevestigt niet wanneer de prijs voor het laatst bij de winkel is waargenomen.
- AH- en Jumbo-records komen uitsluitend uit Checkjebon. De afzonderlijke winkelmodules normaliseren die dataset; zij scrapen de winkels niet.
- De gepubliceerde snapshot bevat alleen Checkjebon-producten die overeenkomen met de 20 producten in de boodschappenlijst; de volledige dataset wordt niet naar bezoekers gestuurd.
- Checkjebon werkt de dataset niet dagelijks bij. De ranglijst gebruikt beschikbare Checkjebon-prijzen ook zonder individuele waarnemingsdatum, maar de resultaten kunnen achterlopen; de getoonde ophaaldatum is de datum waarop het bronbestand is opgehaald, niet de waarnemingsdatum van de prijzen.
- De publieke PrijsProfeet-API mag volgens de [API-voorwaarden](https://www.prijsprofeet.nl/api-voorwaarden) worden gebruikt in een eigen product, met zichtbare bronvermelding en maximaal 24 uur cache voor actuele prijzen. Artikelen 6 en 7 verbieden het nabouwen van een substantieel deel van de database en het publiceren van opgehaalde resultaten als downloadbare dataset/feed, in een publieke repository of via een eigen API. De API biedt geen CORS-toegang voor deze statische GitHub Pages-app; daarom is er geen PrijsProfeet-datafeed geïntegreerd of gegenereerd. Een eventuele API-key is niet in deze repository opgenomen.

De dagelijkse GitHub Actions-taak publiceert hoogstens één snapshot per dag. Mislukte downloads vervangen de laatst succesvolle snapshot niet. Een fout bij het normaliseren van één winkel laat de andere winkel en diens laatst geldige gegevens ongemoeid.

## Ontwikkelen

Er zijn geen externe Python-pakketten nodig.

Start de webapp vanaf de projectroot met:

```sh
python3 -m http.server 8000
```

Open daarna [http://localhost:8000](http://localhost:8000). De webapp leest alleen de gepubliceerde `data/snapshot.json`; hij start geen scrape of API-verzoek. De boodschappenlijst en handmatige productmatches worden lokaal in de browser opgeslagen.

```sh
python3 -m unittest discover -s tests -v
python3 scripts/refresh_snapshot.py
```

De verversing downloadt alleen het openbare Checkjebon-datasetbestand. Bij `429` wordt `Retry-After` gerespecteerd en neemt de wachttijd toe; bij `403` of een HTML-/captcha-respons stopt de importer zonder blokkades te omzeilen.

## Publiceren op GitHub Pages

1. Push de repository naar GitHub met de standaardbranch `main`.
2. Open **Settings → Pages** en kies **GitHub Actions** als build- en deploymentbron.
3. De workflow `Deploy GitHub Pages` publiceert bij pushes naar `main`; `Refresh price snapshot` ververst de snapshot dagelijks en een geslaagde refresh start daarna ook een nieuwe publicatie.
4. Je kunt beide workflows handmatig starten via **Actions → Run workflow**.

De site is volledig statisch en werkt ook onder de project-URL `https://<gebruiker>.github.io/<repository>/`. Alleen GitHub Pages is nodig; er is geen server, externe API-key of Python-runtime voor bezoekers vereist. Python is alleen nodig om lokaal te ontwikkelen en tests of de snapshot-import uit te voeren.