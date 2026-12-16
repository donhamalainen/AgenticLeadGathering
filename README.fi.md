# Agenttipohjainen liidien keruujärjestelmä

[English](README.md) | **Suomeksi**

Moniagenttijärjestelmä, joka etsii, tutkii ja pisteyttää myyntiliidejä verkkosivuja ja
digipalveluja myyvälle yritykselle. Ihminen valitsee toimialan, alueen ja pisteytyskriteerit.
Sen jälkeen agentit:

1. hakevat valitun toimialan ja alueen yritykset suoraan PRH:n rekisteristä (YTJ) ja Verohallinnon
   avoimesta datasta ja valitsevat niistä lupaavimmat,
2. etsivät päättäjien työyhteystiedot yritysten omilta verkkosivuilta ja virallisista dokumenteista,
3. kirjaavat yritysten julkiset taloustiedot,
4. pisteyttävät jokaisen liidin asteikolla 1–100 ihmisen määrittämillä kriteereillä.

Tuloksena on järjestetty liidilista, jonka jokaisella tiedolla on lähde. Järjestelmä ei koskaan ota
yhteyttä keneenkään.

Repositoriossa ei ole tallennettua yritysdataa: jokainen ajo hakee sen uudelleen virallisista avoimista
lähteistä. Toimialan, alueen ja pisteytyskriteerien muuttaminen: [Haun muuttaminen](#haun-muuttaminen).

Oulun yliopiston *AI Engineering* -kurssin (IC00BD87-3002) lopputyö, tekijät Antto Liimatainen ja
Don Hämäläinen. Toteutettu **Microsoft Agent Frameworkilla (Python)** yliopiston **Lehmus AI**
-palvelimella.

![arkkitehtuuri](docs/architecture.png)

## Sisältö

- [Käyttöönotto viidessä vaiheessa](#käyttöönotto-viidessä-vaiheessa)
- [Järjestelmän ajaminen](#järjestelmän-ajaminen)
- [Haun muuttaminen](#haun-muuttaminen)
- [Asetukset (.env)](#asetukset-env)
- [Vianetsintä](#vianetsintä)
- [Agentit](#agentit)
- [Miten järjestelmä toimii](#miten-järjestelmä-toimii)
- [Tietolähteet](#tietolähteet)
- [Testit ja arviointi](#testit-ja-arviointi)
- [Avaimet ja henkilötiedot](#avaimet-ja-henkilötiedot)
- [Projektin rakenne](#projektin-rakenne)

Tekninen dokumentaatio (englanniksi): [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) (orkestrointi ja
turvalukot) ja [docs/EVALUATION.md](docs/EVALUATION.md) (onnistumiskriteerit ja tulokset).

## Käyttöönotto viidessä vaiheessa

Tarvitset **Python 3.11:n tai uudemman**, **Lehmus-API-avaimen** ja **yliopiston verkon tai VPN:n**
(Lehmukseen ei pääse avoimesta internetistä).

**1. Hae koodi**

```bash
git clone <repositorion-osoite>
cd <repositorion-kansio>
```

**2. Luo virtuaaliympäristö ja asenna paketit**

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**3. Luo `.env` ja lisää siihen API-avaimesi**

```bash
cp .env.example .env               # Windows: copy .env.example .env
```

Avaa `.env` ja vaihda `your-lehmus-api-key-here` tilalle oma avaimesi. Se on ainoa pakollinen
arvo: kaikilla muilla asetuksilla on toimiva oletusarvo, ja jokainen on selitetty tiedostossa.

**4. Yhdistä yliopiston VPN:ään** (kampuksella ei tarvita).

**5. Tarkista asennus**

```bash
python main.py --check
```

Tarkistus käy läpi Pythonin, paketit, `.env`-tiedoston, haku- ja kriteeritiedostot,
tulostekansion, Lehmus-avaimen ja verkkoyhteyden, jokaisen käytössä olevan mallin sekä PRH:n
rajapinnan. Jokaisesta ongelmasta se kertoo, miten sen korjaa (suomeksi ja englanniksi). Kun se
tulostaa *Kaikki valmiina*, käynnistä ajo:

```bash
python main.py
```

## Järjestelmän ajaminen

1. Määritä haku tiedostoon `config/search.toml` ja pisteytyskriteerit tiedostoon
   `config/criteria.toml` (ks. [Haun muuttaminen](#haun-muuttaminen)).
2. Aja `main.py`. Komentorivin valinnat ohittavat hakutiedoston:

Kun ohjelma käynnistetään terminaalissa, se kysyy kaksi lyhyttä kysymystä. Painamalla Enteriä
kolme kertaa ajo alkaa oletusasetuksilla.

1. **Malli.** Ohjelma kysyy ensin Lehmukselta, mitkä mallit vastaavat juuri nyt, ja näyttää vain
   ne, joten pois käytöstä olevaa mallia ei voi valita. Vaihtoehto 1 on suositeltu yhdistelmä
   (gemma4-31b supervisorina, qwen3.8-flash asiantuntija-agentteina); Enter pitää `.env`-tiedoston
   mallin.
2. **Kriteerien painot 0–10.** Ohjelma näyttää oletukset tiedostosta `config/criteria.toml`; Enter
   käyttää niitä. Vastaa `e`, jos haluat antaa jokaiselle kriteerille oman painon (0 = ei käytössä).
   Painot koskevat vain tätä ajoa; tiedostoa ei muuteta.

```
Checking which models answer on Lehmus ... / Tarkistetaan, mitkä mallit vastaavat ...

Model / Malli
  1. gemma4-31b + qwen3.8-flash   recommended: ... / suositus: vakaa ohjaaja, perusteellinen haku
  2. gemma4-31b                   fast and steady / nopea ja tasainen
  3. qwen3.8-flash                ... / löysi eniten päättäjiä, hitaampi
Choose a number / Valitse numero [2]:

Rating criteria, importance 0-10 / Pisteytyskriteerit, tärkeys 0-10:
  10  company_size    Maksukyky: verotettava tulo (EUR) julkisista verotiedoista
   8  website_need    Kuinka paljon yritys tarvitsee uudet verkkosivut (myyjän tarjonta)
  ...
Use these? / Käytetäänkö näitä? (y/n, k/e) [y]:
Start the run? / Aloitetaanko ajo? (y/n, k/e) [y]:
```

Komentorivin valinnat:

```bash
python main.py                                         # kysyy mallin ja painot
python main.py --no-input                              # ei kysymyksiä: .env ja asetustiedostot sellaisenaan
python main.py --industries 87 --regions Kainuu        # toinen toimiala ja alue
python main.py --municipalities Oulu Kempele --max-leads 4
python main.py --quiet                                 # tulosta vain loppuyhteenveto
python main.py --list-models                           # käytettävissä olevat mallit
python main.py --model qwen3.8-flash                   # sama malli kaikille agenteille (ei mallikysymystä)
python main.py --supervisor-model gemma4-31b --worker-model qwen3.8-flash
python main.py --check                                 # tarkista asennus
```

Jokainen ajo hakee yritystiedot uudelleen: ajon ensimmäinen haku lukee PRH:sta kaikki valittujen
toimialojen yritykset (TOL 87 ja 88 noin 100 tulossivua) sekä uusimman verotietotiedoston, mikä vie
noin minuutin. Konsolissa näkyy jokainen delegointi, työkalukutsu ja agentin vastaus sitä mukaa
kuin ne tapahtuvat. Tulokset tallentuvat kansioon `outputs/`:

| Tiedosto | Sisältö |
|---|---|
| `leads_*.csv`, `leads_*.md` | Järjestetty liidilista: pisteet ja niiden erittely, yhteystiedot lähteineen ja lähdetyyppeineen, perustelu |
| `leads_*.json` | Samat tiedot koneluettavassa muodossa |
| `evidence_*.json` | Jokaisen lähteenä käytetyn sivun ja dokumentin teksti, jotta yhteystiedot voi tarkistaa jälkikäteen |
| `trace_*.jsonl` | Jokainen delegointi, työkalukutsu (argumentit ja tulos), agentin viesti ja käytetyt mallit |

## Haun muuttaminen

Haku määritellään kolmessa tekstitiedostossa kansiossa `config/`. Python-koodia ei tarvitse muuttaa.
Muokkauksen jälkeen aja `python main.py --check`: se tarkistaa tiedostot ja selittää virheet.

### 1. Mitä haetaan: `config/search.toml`

```toml
[search]
industries = ["87", "88"]              # TOL 2008 -toimialakoodit, 2-5 numeroa
regions = ["Pohjois-Pohjanmaa"]        # maakunnat tiedostosta config/regions.toml
municipalities = []                    # valinnainen: vain nämä maakuntien kunnat
max_leads = 6                          # ajossa tutkittavien yritysten määrä, 1-25
min_taxable_income_eur = 20000         # valinnainen
# founded_before = 2024                # valinnainen
# company_forms = ["Osakeyhtiö"]       # valinnainen
only_employers = true                  # valinnainen
notes = "Suosi yrityksiä, joilla on verkkosivut."
```

| Kenttä | Merkitys | Esimerkki |
|---|---|---|
| `industries` | TOL 2008 -toimialakoodit. Lyhyt koodi kattaa kaikki alatoimialansa: `"87"` kattaa `87101`, `87202`, … | `["62"]` = ohjelmistot ja IT-palvelut, `["56"]` = ravintolat, `["4321"]` = sähköasennus |
| `regions` | Maakunnat, jotka on lueteltu tiedostossa `config/regions.toml` | `["Kainuu"]` |
| `municipalities` | Vain nämä kunnat maakuntien sisältä; `[]` = koko maakunta | `["Oulu", "Kempele"]` |
| `max_leads` | Montako yritystä yksi ajo valitsee ja tutkii (1–25) | `10` |
| `min_taxable_income_eur` | Vähimmäisverotettava tulo uusimmissa verotiedoissa. Yritykset ilman verotietoja jäävät pois. Poista rivi, jos haluat mukaan kaikki | `50000` |
| `founded_before` | Vain ennen tätä vuotta PRH:ssa rekisteröidyt yritykset | `2020` |
| `company_forms` | Vain nämä yhtiömuodot, PRH:n kirjoitusasulla | `["Osakeyhtiö", "Kommandiittiyhtiö"]` |
| `only_employers` | `true` = vain työnantajarekisterissä olevat yritykset (niillä on henkilöstöä) | `false` |
| `notes` | Vapaamuotoiset toiveet agenteille. Ne eivät voi laajentaa yllä olevia rajoja | `"Suosi oululaisia yrityksiä."` |

TOL-koodit: Tilastokeskus, *Toimialaluokitus TOL 2008* (stat.fi/fi/luokitukset/toimiala).
Komentorivi voi ohittaa tiedoston yhden ajon ajaksi:
`python main.py --industries 62 --regions Kainuu --max-leads 4`.

### 2. Missä haetaan: `config/regions.toml`

Listaa jokaisen maakunnan kunnat. Mukana ovat Pohjois-Pohjanmaa ja Kainuu. Muuhun maakuntaan
hakeminen onnistuu lisäämällä maakunta kuntineen, esimerkiksi:

```toml
[regions]
"Lappi" = ["Rovaniemi", "Kemi", "Tornio", "Kemijärvi", "Sodankylä"]   # listaa kaikki kunnat
```

Yritys kuuluu siihen kuntaan, jossa se verotetaan (Verohallinnon tiedot). Jos yritys puuttuu
verotiedoista, käytetään sen PRH-osoitteen postitoimipaikkaa.

### 3. Miten liidit pisteytetään: `config/criteria.toml`

Jokainen `[criteria.<nimi>]`-osio on yksi kriteeri. Pisteet lasketaan kaavalla
`1 + 99 × Σ(paino × pisteet) / Σ(paino)`, joten tulos on aina 1–100.

```toml
[criteria.company_size]
description = "Maksukyky: verotettava tulo (EUR)"
weight = 30                                    # paino suhteessa muihin painoihin
field = "taxable_income_eur"                   # mitä liidin arvoa arvioidaan
bands = [[0, 0.1], [20000, 0.4], [100000, 0.7], [300000, 1.0]]   # arvo >= raja -> pisteet 0..1
missing = 0.3                                  # pisteet, kun arvoa ei tiedetä

[criteria.website_need]
weight = 25
field = "website_status"
map = { none = 1.0, down = 1.0, ok = 0.3 }     # arvo -> pisteet 0..1
missing = 0.8
```

- **Muuta painoa**, jos haluat kriteerin vaikuttavan enemmän tai vähemmän; `0` jättää sen huomiotta.
  Yhden ajon painot (0–10) voi antaa myös silloin, kun `main.py` kysyy niitä.
- **`bands`** on numeroille, **`map`** luokille. Pisteet ovat välillä 0–1.
- **Arvioitavat kentät:** `taxable_income_eur`, `website_status` (`none`, `down`, `ok`),
  `contact_level` (`decision_maker`, `other`, `not_found`), `company_age_years`, `company_form`,
  `vat_registered` (`"true"`, `"false"`), `employer_registered` (`"true"`, `"false"`).
- Uuden kriteerin saa lisäämällä uuden osion, jossa on `weight`, `field` sekä `bands` tai `map`.

## Asetukset (.env)

Kaikki asetukset ovat `.env`-tiedostossa. `.env.example` listaa ne kaikki ja selittää jokaisen
suomeksi ja englanniksi. Vain API-avain on pakollinen.

| Muuttuja | Oletus | Merkitys |
|---|---|---|
| `LEHMUS_API_KEY` | (pakollinen) | Oma Lehmus-API-avaimesi |
| `LEHMUS_BASE_URL` | `https://api.lehmus-ai.oulu.fi/v1` | API-osoite |
| `LEHMUS_API_MODE` | `responses` | `responses` = `/v1/responses`, `chat` = `/v1/chat/completions` |
| `LEHMUS_MODEL` | `gemma4-31b` | Kaikkien agenttien malli: nimi listasta `--list-models` tai Lehmuksen mallitunnus |
| `LEHMUS_SUPERVISOR_MODEL`, `LEHMUS_WORKER_MODEL` | `LEHMUS_MODEL` | Eri mallit supervisorille ja neljälle asiantuntija-agentille |
| `LEADS_MAX_PAGES` | `40` | Ajon haettavien verkkosivujen enimmäismäärä |
| `LEADS_FETCH_TIMEOUT` | `10` | Yhden verkkosivun aikakatkaisu sekunteina |
| `LEADS_USE_TAX_DATA` | `true` | Verotettava tulo Verohallinnon avoimesta datasta |
| `LEADS_USER_AGENT` | sisäänrakennettu | Verkkosivuille lähetettävä User-Agent |
| `LEADS_SEARCH_FILE`, `LEADS_CRITERIA_FILE`, `LEADS_REGIONS_FILE`, `LEADS_OUTPUT_DIR` | `config/…`, `outputs` | Muut tiedostot; suhteellinen polku on suhteessa projektikansioon |

Komentorivin valinnat (`--model` ja muut) ohittavat `.env`-tiedoston yhden ajon ajaksi.

**Mallin valinta.** Vertailussamme (12 yritystä, 3 ajoa per malli,
[docs/EVALUATION.md](docs/EVALUATION.md)) `qwen3.8-flash` löysi selvästi enemmän päättäjiä ja
`gemma4-31b` oli nopeampi ja tasaisempi. Kumpikaan malli ei tuottanut yhtään keksittyä
yhteystietoa.

## Vianetsintä

`python main.py --check` löytää useimmat ongelmat. Yleisimmät:

| Viesti | Mitä tehdä |
|---|---|
| *.env-tiedosto puuttuu* | `cp .env.example .env` ja lisää avaimesi |
| *LEHMUS_API_KEY on vielä esimerkkiarvo* | Vaihda `.env`-tiedostossa `your-lehmus-api-key-here` tilalle oma avaimesi |
| *Lehmus API not reachable* | Yhdistä yliopiston VPN:ään; tarkista `LEHMUS_BASE_URL` |
| *Lehmus rejected the API key (HTTP 401)* | Kopioi koko avain uudelleen `.env`-tiedostoon ilman välilyöntejä ja lainausmerkkejä |
| *Model … did not answer* | Valitse toinen malli (`python main.py --list-models`); malli voi olla hetken pois käytöstä Lehmuksessa |
| *missing packages: …* | Aktivoi virtuaaliympäristö ja aja `pip install -r requirements.txt` |
| *PRH open data API not reachable* | Yrityshaku tarvitsee PRH:n. Tarkista verkkoyhteys tai yritä myöhemmin (huoltokatkoja on joskus) |
| *Tax open data not reachable* | Tarkista yhteys, tai aseta `LEADS_USE_TAX_DATA=false` ja poista `min_taxable_income_eur` |
| *tuntematon maakunta* | Lisää maakunta kuntineen tiedostoon `config/regions.toml` |

## Agentit

| Agentti | Rooli | Työkalut |
|---|---|---|
| LeadSupervisor | Suunnittelee työn, delegoi asiantuntijoille, seuraa etenemistä, vie listan ulos | neljä asiantuntijaa (agentit työkaluina), `get_progress`, `export_leads` |
| CompanyFinder | Hakee hakumäärittelyn yritykset suoraan PRH:sta ja verotiedoista, valitsee parhaat | `search_companies`, `check_prh`, `shortlist_companies`, `get_company` |
| ContactResearcher | Etsii päättäjien työyhteystiedot yritysten verkkosivuilta ja virallisista dokumenteista | `get_company`, `check_prh`, `fetch_page`, `record_contact`, `record_no_contact` |
| FinanceAnalyst | Kirjaa julkiset taloustiedot (verotettava tulo, ALV- ja työnantajarekisteröinti), tai "ei saatavilla" arvauksen sijaan | `get_registry_financials`, `record_financials` |
| LeadScorer | Soveltaa ihmisen kriteerejä (laskenta koodissa) ja perustelee jokaisen pistemäärän | `get_criteria`, `score_lead`, `record_rationale` |

## Miten järjestelmä toimii

**Orkestrointimalli: supervisor (hierarkkinen / orchestrator–worker) ja rinnakkaiset
alitehtävät.** LeadSupervisorilla ei ole omia datatyökaluja. Se kutsuu neljää asiantuntijaa
työkaluina ja voi kutsua useaa kerralla, esimerkiksi yhteystietohakua kolmelle yritysjoukolle ja
taloustietoja rinnakkain. Asiantuntijat eivät keskustele keskenään. Jokainen kirjaa tarkistetut
tuloksensa yhteiseen **liidivarastoon** (lead store), josta supervisor lukee etenemisen.

Koska kaikki tulokset ovat liidivarastossa, ajo voi toipua katkoksesta: jos supervisor lopettaa
ennen tulosten vientiä (malli päättää joskus vuoronsa liian aikaisin), järjestelmä käynnistää sen
uudelleen nykyisestä tilanteesta, enintään kahdesti, eikä aloita alusta.

**Turvalukot ovat koodissa, eivät vain kehotteissa:**

- Työkalut pitävät kiinni hakumäärittelystä: tekoäly ei voi valita muuta toimialaa tai aluetta.
- Yhteystieto hyväksytään vain, jos nimi, titteli, sähköposti ja puhelinnumero löytyvät sivulta,
  joka on oikeasti haettu tässä ajossa. "Päättäjäksi" kelpaa vain, jos nimen vieressä on päättäjän
  titteli (toimitusjohtaja, omistaja, yrittäjä, johtaja-titteli, *tj*); yksikön ja tiimin vetäjät
  kirjataan muiksi yhteystiedoiksi. Enintään kaksi yhteystietoa yritystä kohden, ei tuplia.
- Taloustietojen pitää vastata rekisteriä.
- Pisteet lasketaan koodissa kriteeritiedostosta; malli vain perustelee ne.
- Verkkoyhteydet: vain http(s), yksityiset ja paikalliset osoitteet estetty (myös uudelleenohjausten
  jälkeen), robots.txt:tä noudatetaan, ajolla on sivubudjetti, ja sivujen tekstiä käsitellään
  epäluotettavana datana.

## Tietolähteet

Kaikki yritystiedot haetaan jokaisella ajolla uudelleen virallisista avoimista lähteistä. Mitään
tallennettua yrityslistaa ei käytetä.

- **PRH:n avoin rajapinta** (`avoindata.prh.fi/opendata-ytj-api/v3`, maksuton, ei avainta): kaikki
  yritykset, joiden päätoimiala kuuluu valittuihin toimialoihin, sekä niiden tila (toiminnassa,
  konkurssissa, selvitystilassa…), yhtiömuoto, rekisteröintipäivä, verkkosivu, osoite sekä ALV- ja
  työnantajarekisteröinti. Toimintansa lopettaneita yrityksiä ei koskaan valita. Sisältää
  Patentti- ja rekisterihallituksen (PRH) dataa, lisenssi CC BY 4.0.
- **Verohallinnon avoin data** (`vero.fi/avoindata`, maksuton): uusin vuosittainen yhteisöjen
  tuloverotuksen julkisten tietojen tiedosto antaa yrityksen verotettavan tulon ja kotikunnan.
  Sivu luetaan jokaisella ajolla ja uusin tiedosto valitaan; tiedosto (noin 27 Mt) säilytetään
  kansiossa `outputs/.cache/` ja ladataan uudelleen vain, kun palvelin kertoo sen muuttuneen.
  Lisenssi CC BY 4.0. Liikevaihto ei ole julkista avointa dataa, joten se kirjataan "ei saatavilla".
- **Yritysten verkkosivut ja niiden viralliset dokumentit** (HTML, PDF ja Word): ensin
  yhteystietosivu. Jos siellä ei mainita päättäjää, tietosuojaseloste tai rekisteriseloste sekä
  omavalvontasuunnitelma, joka hoivapalvelujen tuottajien on julkaistava. Jokaiseen yhteystietoon
  kirjataan, millaisesta lähteestä se on. Se, toimiiko yrityksen verkkosivu, ratkaistaan avaamalla se.

## Testit ja arviointi

```bash
python -m pytest -q              # yksikkötestit + päästä päähän -testi (ei verkkoa, ei API-avainta)
python -m tests.offline_demo     # koko ajo käsikirjoitettua mallia ja testisivustoja vasten
python -m eval.run_eval --runs 3 # onnistumiskriteerit SC2–SC5 Lehmuksella; tekee SC1-tarkistuslomakkeet
python -m eval.run_eval --score-sheet outputs/verify_SC1_run1_....csv   # SC1 käsin tarkistuksen jälkeen
python -m eval.compare_models --models gemma4-31b qwen3.8-flash --companies 12 --runs 3
python -m eval.compare_models --models gemma4-31b+qwen3.8-flash --runs 3   # supervisor+asiantuntijat
python scripts/check_lehmus.py   # testaa jokaisen Lehmus-mallin työkalukutsulla
```

`compare_models` antaa jokaiselle mallille samat yritykset (hakualueen N suurinta verotettavan
tulon mukaan) ja kirjoittaa vertailutaulukon (`outputs/compare_*.md`) sekä SC1-lomakkeet, joissa
näkyy lähdeteksti jokaisen yhteystiedon ympäriltä käsin tarkistamista varten.

Testimalli (`tests/mock_lehmus_server.py`) **ei** ole kielimalli. Se toistaa ennalta kirjoitetun
suunnitelman, joten kaiken muun kuin mallin voi testata ilman verkkoa: HTTP-kutsut, agentit
työkaluina, rinnakkaiset kutsut, turvalukot ja tulostiedostot. Se yrittää myös kirjata keksityn
sähköpostiosoitteen, joka turvalukon pitää hylätä.

## Avaimet ja henkilötiedot

- **API-avain on vain `.env`-tiedostossa**, jonka git ohittaa. `.env.example` sisältää vain
  esimerkkiarvon.
- **Git ohittaa kansion `outputs/`**: ajotuloksissa on oikeiden ihmisten nimiä ja työyhteystietoja.
- **Pre-commit-hook**: aja kerran omassa kloonissasi `git config core.hooksPath .githooks`. Sen
  jälkeen jokainen commit tarkistetaan: `.env`-tiedostoja ja ajotuloksia ei hyväksytä, ja commit
  pysähtyy, jos jokin näyttää API-avaimelta tai tunnisteelta. Saman tarkistuksen voi ajaa milloin
  tahansa: `python scripts/make_submission.py --check`.
- **Kurssipalautuksen zip**: tee se aina skriptillä, ei käsin. Se jättää pois `.env`-tiedoston,
  `.venv`-kansion ja `outputs/`-kansion, tarkistaa jokaisen tiedoston (myös .docx- ja
  .pptx-tiedostojen tekstin) ja kieltäytyy tekemästä zipiä, jos se löytää avaimen:

```bash
python scripts/make_submission.py --out ~/Desktop/submission.zip \
    --extra "Final project report.docx" "AI Engineering - Agents.pptx"
```

## Projektin rakenne

```
main.py                    komentorivin käynnistys (myös: --check, --list-models)
.env.example               kaikki asetukset selityksineen (kopioi nimelle .env)
config/search.toml         ihmisen määrittämä haku (toimiala, alue, rajat)
config/criteria.toml       ihmisen määrittämät pisteytyskriteerit ja painot
config/regions.toml        maakuntien kunnat
leadgather/agents.py       viisi agenttia, niiden ohjeet ja rajat
leadgather/tools.py        jokaisen agentin työkalut turvalukkoineen
leadgather/workflow.py     ajaa yhden työn (ja käynnistää liian aikaisin lopettaneen supervisorin uudelleen)
leadgather/store.py        yhteinen liidivarasto: tarkistetut tiedot ja lähteet
leadgather/web.py          suojattu verkkohaku; HTML-, PDF- ja Word-teksti
leadgather/prh.py          PRH:n avoimen rajapinnan asiakas (yritykset)
leadgather/vero.py         Verohallinnon avoin data (verotettava tulo, kotikunta)
leadgather/registry.py     yhdistää PRH:n ja verotiedot joka ajolla; hakusuodattimet
leadgather/scoring.py      deterministinen pisteytys 1–100
leadgather/config.py       asetukset .env-tiedostosta, haku- ja kriteeritiedostot
leadgather/doctor.py       asennuksen tarkistus (python main.py --check)
leadgather/interactive.py  ajoa edeltävät kysymykset (malli, kriteerien painot 0-10)
leadgather/tracing.py      konsolitulostus ja JSONL-loki
eval/run_eval.py           onnistumiskriteerien arviointi
eval/compare_models.py     mallivertailu samoilla yrityksillä
scripts/check_lehmus.py    testaa jokaisen Lehmus-mallin
scripts/make_submission.py avainten tarkistus ja palautus-zip
tests/                     yksikkötestit, päästä päähän -testi, testimalli, testisivustot, testi-PRH ja -verodata
docs/                      arkkitehtuurikaavio, toimintakuvaus, arviointi
.githooks/pre-commit       estää commitit, joissa on avaimia tai ajotuloksia
```
