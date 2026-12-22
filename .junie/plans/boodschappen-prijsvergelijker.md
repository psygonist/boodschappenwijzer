---
sessionId: session-261222-202656-1fgx
---

# Requirements

### Doel
Bouw een Nederlandstalige, mobielvriendelijke app die een boodschappenlijstje vergelijkt op totaalprijs bij Albert Heijn, Jumbo, Dirk, Lidl, Aldi en Plus. De eerste werkende versie omvat AH en Jumbo en een catalogus van 20 basisproducten.

### Functionele scope
- Kies aanklikbare producten per categorie, zoek producten en stel aantallen in.
- Kies per product de goedkoopste gelijkwaardige variant of een specifiek merk.
- Vergelijk alleen equivalente varianten, reken naar prijs per kg/liter/stuk en tel hele verpakkingen.
- Toon de gekozen winkelmatch en laat die corrigeren; onthoud correcties op dit apparaat.
- Rangschik volledige winkelmandjes. Een winkel met ontbrekende producten kan niet als goedkoopste van het volledige lijstje winnen; toon daarnaast een vergelijking op gedeelde producten.
- Toon aanbiedingen afzonderlijk inclusief voorwaarden en einddatum, plus productdetails, prijsdatum en verschil met de goedkoopste geldige totaalprijs.
- Gebruik voor de eerste versie uitsluitend de openbare Checkjebon-dataset, met bronvermelding; voer geen scraping uit.
- Gebruik PrijsProfeet niet zolang de gekozen statische snapshotarchitectuur geldt; de gedeelde API-sleutel wordt niet opgeslagen of gebruikt.

### Bron- en gegevensregels
- Bezoekers starten nooit een scrape; publiceer hoogstens dagelijks een gecachte snapshot.
- Gebruik een aparte, foutgeïsoleerde adapter per winkel om de Checkjebon-data te normaliseren; directe winkeladapters blijven uitgeschakeld en sturen geen requests.
- Download de openbare dataset hoogstens eenmaal per dagelijkse taak en gebruik een herkenbare User-Agent voor de importer.
- Respecteer `Retry-After` en verhoog wachttijden bij 429. Stop en log bij 403 of captcha; omzeil geen blokkades.
- Meld niet-bevestigde bronnen en presenteer ongedateerde, ontbrekende of geschatte prijzen nooit als echte prijswaarnemingen.

# Technical Design

### Huidige bevindingen
- De projectmap is leeg; er zijn geen bestaande modules, frameworkkeuzes, implementatiepatronen of tests om op voort te bouwen.
- De Checkjebon-repository beschrijft prijsdata als open en herbruikbaar en heeft een MIT-repositorylicentie. Er is geen afzonderlijke datalicentie bevestigd; neem bronvermelding op. De README noemt frequente updates; de GitHub-pagina toonde tijdens onderzoek een update van `data/supermarkets.json` op 12 december 2026. Een commitdatum is geen garantie voor de waarnemingsdatum van iedere prijs.
- Checkjebon noemt AH, Jumbo, Dirk en Plus; Aldi heeft volgens de README een beperkt assortiment en Lidl ontbreekt. Dit maakt Checkjebon een mogelijke basis, niet een garantie op dekking van alle 20 producten.
- De Checkjebon-snapshot bevat productprijzen en verpakkingsgroottes voor AH en Jumbo, maar geen individuele prijswaarnemingsdatums. Behandel deze prijzen daarom niet als actuele prijswaarnemingen.
- De gebruiker heeft scraping uitgesloten. AH’s `robots.txt`-aanvraag werd geblokkeerd; Jumbo’s officiële voorwaarden bevatten beperkingen op geautomatiseerde extractie. Directe winkeladapters blijven uitgeschakeld, ongeacht of ontbrekende producten bestaan.
- PrijsProfeet mag met bronvermelding en een cache van maximaal 24 uur in een eigen product worden gebruikt, maar de API-voorwaarden verbieden het nabouwen van de database en het publiceren van opgehaalde resultaten als downloadbare dataset/feed, openbare repository of eigen API. De API heeft geen CORS-toegang voor deze statische GitHub Pages-app, dus er is geen toegestane client-side datafeed.
- De site wordt als statische artifact naar GitHub Pages gepubliceerd; relatieve URLs ondersteunen zowel een rootdomein als de projectsubmap. Een geslaagde dagelijkse snapshotverversing triggert opnieuw publicatie.

### Architectuurkeuzes
- Gebruik dagelijkse statische JSON-snapshots. De ingestietaak leest toegestane bronnen en publiceert een gecachte snapshot; de webapp leest alleen die snapshot en heeft geen scrapefunctionaliteit.
- Houd de Checkjebon-import en de AH-/Jumbo-normalisatie afzonderlijk. Een fout in één winkelmapping mag de andere feed en de laatst succesvolle snapshot niet ongeldig maken.
- Sla bron, eventuele prijswaarnemingsdatum, snapshotdatum en feedstatus op. Ontbrekende waarnemingsdatums blijven expliciet `null` en sluiten die prijs uit van vergelijking.
- Bewaar matchcorrecties lokaal in browseropslag; accounts en synchronisatie tussen apparaten vallen buiten scope.

### Datamodel
- `CanonicalProduct`: stabiele ID, naam, categorie, vergelijkingskenmerken (bijv. vetpercentage, vers/diepvries) en vergelijkbasiseenheid (`kg`, `l` of `stuk`).
- `RetailerOffer`: winkel, winkelproduct-ID, naam/merk, verpakkingshoeveelheid en eenheid, reguliere prijs, eventuele aanbiedingsprijs/-regel, voorwaarden, begin/einddatum, bronverwijzing en waarnemingsdatum.
- `PriceSnapshot`: schemaversie, publicatietijd, winkel/feedstatus en de beschikbare productaanbiedingen.
- `ShoppingListItem`: canoniek product, gewenste hoeveelheid en voorkeur `goedkoopste` of een specifiek merk.
- `MatchOverride`: canoniek product + winkel gekoppeld aan het gekozen winkelproduct-ID; lokaal op het apparaat opgeslagen.
- Vergelijkingsuitvoer: aantal hele verpakkingen (`ceil(gevraagde hoeveelheid / verpakkingshoeveelheid)`), totaal, ontbrekende producten, subtotalen op gedeelde producten en toepasbare aanbiedingen.

### Componenten en gegevensstroom
Maak conceptuele modules voor `ingestion/checkjebon`, `ingestion/retailers/{ah,jumbo,dirk,lidl,aldi,plus}`, `domain/units`, `domain/matching`, `domain/comparison`, het snapshot-schema en de lijst-/resultaatweergaven. De precieze taal en webtooling worden bij implementatie op de lege repository afgestemd.

```mermaid
graph LR
  C[Checkjebon] --> I[Ingestie]
  R[Toegestane winkelbronnen] --> A[Winkeladapters]
  I --> J[Dagelijkse taak]
  A --> J
  J --> S[Gecachte JSON snapshot]
  S --> W[Webapp]
  W --> L[Lokale matchcorrecties]
```

# Testing

### Validatie
- Schrijf geautomatiseerde unittests voor massa-/volumeconversies naar kg/l en voor stuks, inclusief ongeldige of ontbrekende eenheden.
- Test productmatching op gelijke varianten en uitsluiting van halfvol/vol en vers/diepvries-mismatches.
- Test verpakkingsafronding, toepasbaarheid van actievoorwaarden, ontbrekende producten en de regel dat een onvolledige winkel niet de winnaar van het volledige mandje wordt.
- Test dat subtotalen voor gedeelde producten correct blijven, een matchcorrectie de gekozen match vervangt en een fout in één winkeladapter andere snapshots niet blokkeert.
- Controleer de 20-producten/2-winkels-flow met fixturedata; markeer niet-beschikbare prijzen expliciet en controleer dat elke getoonde prijs een datum heeft.

# Delivery Steps

### ✓ Step 1: Bouw Checkjebon-import en snapshots voor AH en Jumbo
Er staat een versiebeheerbare, gecachte snapshot met een 20-productenbasis voor de eerste twee winkels.
- Implementeer de Checkjebon-import en normaliseer de AH- en Jumbo-records naar het snapshotschema, zonder ontbrekende observatiedatums in te vullen.
- Neem bronvermelding op; verstuur geen directe requests naar supermarkten en houd de directe winkeladapters uitgeschakeld.
- Voeg geïsoleerde AH- en Jumbo-normalisatiemodules en dagelijkse verwerking toe; één foutieve winkelmapping mag de laatst geldige snapshot en andere winkel niet blokkeren.
- Begrens de datasetdownload tot één request per taak, gebruik een herkenbare User-Agent, respecteer `Retry-After` bij 429 en stop/log bij 403 of captcha.
- Sla bron-, snapshot- en eventuele prijswaarnemingsdatums op; bezoekers laden alleen de gepubliceerde snapshot.

### ✓ Step 2: Implementeer productmodel en vergelijkingslogica
De domeinlaag vergelijkt de 20 basisproducten op eenheden, equivalente varianten en volledige verpakkingen.
- Definieer canonieke producten, winkelproducten, aanbiedingen, snapshotstatus en matchcorrecties volgens het technische datamodel.
- Implementeer conversie naar kg/l/stuk en prijs per vergelijkbasiseenheid.
- Implementeer variantfilters voor kenmerken zoals vetpercentage en vers/diepvries, plus keuze goedkoopste variant of merk.
- Bereken hele verpakkingen, geldige actievoorwaarden, ontbrekende producten en subtotalen voor gedeelde producten.
- Voeg geautomatiseerde tests toe voor eenheidsomrekening en productmatching, inclusief conversie-, variant-, afrondings- en ontbrekende-productgevallen.

### ✓ Step 3: Bouw boodschappenlijst en correctiebediening
Gebruikers kunnen een lijst van basisproducten samenstellen, zoeken, aantallen kiezen en winkelmatches corrigeren.
- Maak categoriegerichte, aanklikbare producten voor de 20-productencatalogus.
- Voeg zoekfunctie, aantallen en voorkeur per item (goedkoopste variant of specifiek merk) toe.
- Toon de winkelproductmatch die de vergelijking zal gebruiken en bied een handmatige correctie aan.
- Sla correcties lokaal op het apparaat op en pas ze opnieuw toe bij volgende bezoeken.

### ✓ Step 4: Toon prijsranglijst en winkelmanddetails
De app toont een bruikbare, mobielvriendelijke prijsvergelijking voor AH en Jumbo.
- Toon totaalprijs per winkel, verschil ten opzichte van de goedkoopste geldige volledige winkelmand en prijsdatum.
- Markeer ontbrekende producten; sluit onvolledige mandjes uit als volledige-mandwinnaar en toon een afzonderlijke vergelijking op gedeelde producten.
- Toon per product de gekozen match, verpakkingsberekening en reguliere prijs; presenteer aanbiedingen apart met voorwaarden en einddatum.
- Maak lijst- en resultaatweergaven bruikbaar op mobiele schermen en valideer de volledige 20-productenflow met fixturedata.

### Step 5: Breid winkeldekking veilig uit (geblokkeerd)
Geen aanvullende winkelbron is momenteel geschikt voor de statische GitHub Pages-app: er wordt niet gescrapet en de PrijsProfeet-API kan niet via een client-side bestand/feed worden doorgeleverd.
- Houd extra winkels uitgeschakeld totdat een bron met een passende licentie voor statische publicatie beschikbaar is.
- Gebruik PrijsProfeet alleen via een toegestane productintegratie; kopieer de database niet en publiceer API-resultaten niet als bestand, feed of eigen API.
- Heropen deze stap als de hosting een geautoriseerde serverroute krijgt of als een databestand met passende publicatie-/redistributierechten wordt verkregen.

### ✓ Step 6: Publiceer de statische app op GitHub Pages
GitHub Pages serveert alleen de frontend en de gefilterde, statische snapshot; dagelijkse gegevensverversingen publiceren de app opnieuw.
- Gebruik relatieve paden zodat assets en gegevens ook onder een repository-subpad werken.
- Bouw een Pages-artifact met uitsluitend de benodigde HTML, CSS, JavaScript en catalogussnapshot.
- Publiceer bij wijzigingen op `main`, handmatig en na een succesvolle dagelijkse snapshotverversing.