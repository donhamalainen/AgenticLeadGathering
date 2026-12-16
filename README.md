# Agentic lead gathering system

**English** | [Suomeksi](README.fi.md)

A multi-agent system that finds, researches and rates sales leads for a company that sells
websites and digital services. A person chooses the field, the area and the rating criteria.
The agents then:

1. fetch the companies of the chosen field and area live from the PRH register (YTJ) and the Tax
   Administration's open data, and shortlist the most promising ones,
2. find decision-makers' work contact details on the companies' own websites and official documents,
3. record the companies' public financial figures,
4. rate each lead from 1 to 100 with the human-defined criteria.

The result is a ranked lead list where every value has a source. The system never contacts anyone.

No company data is stored in the repository: every run fetches it again from the official open
data. How to change the field, area and rating criteria: [Changing the search](#changing-the-search).

Final project of the course *AI Engineering* (IC00BD87-3002), University of Oulu, by
Antto Liimatainen and Don Hämäläinen. Built with **Microsoft Agent Framework (Python)** on the
University's **Lehmus AI** server.

![architecture](docs/architecture.png)

## Contents

- [Setup in five steps](#setup-in-five-steps)
- [Running the system](#running-the-system)
- [Changing the search](#changing-the-search)
- [Settings (.env)](#settings-env)
- [Troubleshooting](#troubleshooting)
- [Agents](#agents)
- [How it works](#how-it-works)
- [Data sources](#data-sources)
- [Tests and evaluation](#tests-and-evaluation)
- [Secrets and personal data](#secrets-and-personal-data)
- [Project layout](#project-layout)

Technical details: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) (orchestration and guardrails) and
[docs/EVALUATION.md](docs/EVALUATION.md) (success criteria and results).

## Setup in five steps

You need **Python 3.11 or newer**, a **Lehmus API key** and the **University network or VPN**
(Lehmus is not reachable from the open internet).

**1. Get the code**

```bash
git clone <repository-url>
cd <repository-folder>
```

**2. Create a virtual environment and install the packages**

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**3. Create `.env` and put your API key in it**

```bash
cp .env.example .env               # Windows: copy .env.example .env
```

Open `.env` and replace `your-lehmus-api-key-here` with your own key. That is the only required
value: every other setting has a working default and is explained in the file itself.

**4. Connect to the University VPN** (not needed on campus).

**5. Check the setup**

```bash
python main.py --check
```

The check goes through Python, the packages, `.env`, the search and criteria files, the output
folder, the Lehmus key and network, every model in use and the PRH API. For each problem it says
how to fix it (in English and Finnish). When it prints *Everything is ready*, start a run:

```bash
python main.py
```

## Running the system

1. Define the search in `config/search.toml` and the rating criteria in `config/criteria.toml`
   (see [Changing the search](#changing-the-search)).
2. Run `main.py`. Command-line options override the search file:

When started in a terminal, the program asks two short questions. Pressing Enter three times
starts a run with the defaults.

1. **The model.** The program first asks Lehmus which models answer right now and lists only those,
   so a model that is down cannot be chosen. Option 1 is the recommended combination (gemma4-31b as
   the supervisor, qwen3.8-flash as the specialists); Enter keeps the model in `.env`.
2. **The criteria weights, 0–10.** The defaults from `config/criteria.toml` are shown; Enter uses
   them. Answer `n` to give each criterion its own weight (0 = not used). The weights apply to this
   run only; the file is not changed.

```
Checking which models answer on Lehmus ... / Tarkistetaan, mitkä mallit vastaavat ...

Model / Malli
  1. gemma4-31b + qwen3.8-flash   recommended: steady supervisor, thorough research / ...
  2. gemma4-31b                   fast and steady / nopea ja tasainen
  3. qwen3.8-flash                found the most decision-makers, slower / ...
Choose a number / Valitse numero [2]:

Rating criteria, importance 0-10 / Pisteytyskriteerit, tärkeys 0-10:
  10  company_size    Maksukyky: verotettava tulo (EUR) julkisista verotiedoista
   8  website_need    Kuinka paljon yritys tarvitsee uudet verkkosivut (myyjän tarjonta)
  ...
Use these? / Käytetäänkö näitä? (y/n, k/e) [y]:
Start the run? / Aloitetaanko ajo? (y/n, k/e) [y]:
```

Options on the command line:

```bash
python main.py                                         # asks the model and the weights
python main.py --no-input                              # no questions: .env and config files as they are
python main.py --industries 87 --regions Kainuu        # another field and area
python main.py --municipalities Oulu Kempele --max-leads 4
python main.py --quiet                                 # print only the final summary
python main.py --list-models                           # model names you can use
python main.py --model qwen3.8-flash                   # one model for all agents (no model question)
python main.py --supervisor-model gemma4-31b --worker-model qwen3.8-flash
python main.py --check                                 # check the setup
```

Every run fetches the company data again: the first search of a run reads all companies of the
chosen industries from PRH (about 100 result pages for TOL 87 and 88) and the newest tax data
file, which takes about a minute. The console shows every delegation, tool call and agent reply as
it happens. Results go to `outputs/`:

| File | Content |
|---|---|
| `leads_*.csv`, `leads_*.md` | Ranked lead list: score and its breakdown, contacts with source and source type, rationale |
| `leads_*.json` | The same data, machine-readable |
| `evidence_*.json` | Text of every page and document used as a source, so each contact can be checked again |
| `trace_*.jsonl` | Every delegation, tool call (arguments and result), agent message and the models used |

## Changing the search

The search is defined in three text files in `config/`. You do not need to change any Python code.
After editing, run `python main.py --check`: it checks the files and explains any mistake.

### 1. What to search: `config/search.toml`

```toml
[search]
industries = ["87", "88"]              # TOL 2008 industry codes, 2-5 digits
regions = ["Pohjois-Pohjanmaa"]        # regions defined in config/regions.toml
municipalities = []                    # optional: only these municipalities of the regions
max_leads = 6                          # companies researched per run, 1-25
min_taxable_income_eur = 20000         # optional
# founded_before = 2024                # optional
# company_forms = ["Osakeyhtiö"]       # optional
only_employers = true                  # optional
notes = "Prefer companies that have a website."
```

| Field | Meaning | Example |
|---|---|---|
| `industries` | TOL 2008 industry codes. A shorter code covers all its sub-industries: `"87"` covers `87101`, `87202`, … | `["62"]` = IT services, `["56"]` = restaurants, `["4321"]` = electrical installation |
| `regions` | Regions (maakunta) listed in `config/regions.toml` | `["Kainuu"]` |
| `municipalities` | Only these municipalities inside the regions; `[]` = the whole region | `["Oulu", "Kempele"]` |
| `max_leads` | How many companies one run shortlists and researches (1–25) | `10` |
| `min_taxable_income_eur` | Minimum taxable income in the newest tax data. Companies without tax data are left out. Remove the line to include every company | `50000` |
| `founded_before` | Only companies registered in PRH before this year | `2020` |
| `company_forms` | Only these company forms, written as PRH writes them | `["Osakeyhtiö", "Kommandiittiyhtiö"]` |
| `only_employers` | `true` = only companies in the employer register (they have staff) | `false` |
| `notes` | Free-text wishes for the agents. They cannot widen the limits above | `"Prefer companies in Oulu."` |

TOL codes: Statistics Finland, *Standard Industrial Classification TOL 2008*
(stat.fi/en/luokitukset/toimiala). The command line can override the file for one run:
`python main.py --industries 62 --regions Kainuu --max-leads 4`.

### 2. Where to search: `config/regions.toml`

Lists the municipalities of each region. Pohjois-Pohjanmaa and Kainuu are included. To search in
another region, add it with its municipalities, for example:

```toml
[regions]
"Lappi" = ["Rovaniemi", "Kemi", "Tornio", "Kemijärvi", "Sodankylä"]   # list every municipality
```

A company belongs to the municipality where it is taxed (Tax Administration data). If it is not in
the tax data, the post office of its PRH address is used.

### 3. How to rate the leads: `config/criteria.toml`

Each `[criteria.<name>]` section is one criterion. The score is
`1 + 99 × Σ(weight × points) / Σ(weight)`, so it is always 1–100.

```toml
[criteria.company_size]
description = "Ability to pay: taxable income (EUR)"
weight = 30                                    # importance relative to the other weights
field = "taxable_income_eur"                   # which value of the lead is rated
bands = [[0, 0.1], [20000, 0.4], [100000, 0.7], [300000, 1.0]]   # value >= threshold -> points 0..1
missing = 0.3                                  # points when the value is unknown

[criteria.website_need]
weight = 25
field = "website_status"
map = { none = 1.0, down = 1.0, ok = 0.3 }     # value -> points 0..1
missing = 0.8
```

- **Change a weight** to make a criterion more or less important; set it to `0` to ignore it. For a
  single run you can also give the weights (0–10) when `main.py` asks for them.
- **`bands`** are for numbers, **`map`** for categories. Points are between 0 and 1.
- **Fields you can rate:** `taxable_income_eur`, `website_status` (`none`, `down`, `ok`),
  `contact_level` (`decision_maker`, `other`, `not_found`), `company_age_years`, `company_form`,
  `vat_registered` (`"true"`, `"false"`), `employer_registered` (`"true"`, `"false"`).
- To add a criterion, add a new section with `weight`, `field` and `bands` or `map`.

## Settings (.env)

All settings live in `.env`. `.env.example` lists every one of them with an explanation in
English and Finnish. Only the API key is required.

| Variable | Default | Meaning |
|---|---|---|
| `LEHMUS_API_KEY` | (required) | Your own Lehmus API key |
| `LEHMUS_BASE_URL` | `https://api.lehmus-ai.oulu.fi/v1` | API address |
| `LEHMUS_API_MODE` | `responses` | `responses` = `/v1/responses`, `chat` = `/v1/chat/completions` |
| `LEHMUS_MODEL` | `gemma4-31b` | Model for all agents: a name from `--list-models` or a raw Lehmus model id |
| `LEHMUS_SUPERVISOR_MODEL`, `LEHMUS_WORKER_MODEL` | `LEHMUS_MODEL` | Separate models for the supervisor and the four specialists |
| `LEADS_MAX_PAGES` | `40` | Hard limit on web pages fetched per run |
| `LEADS_FETCH_TIMEOUT` | `10` | Timeout of one web page, seconds |
| `LEADS_USE_TAX_DATA` | `true` | Taxable income from the Tax Administration's open data |
| `LEADS_USER_AGENT` | built-in | User-Agent sent to websites |
| `LEADS_SEARCH_FILE`, `LEADS_CRITERIA_FILE`, `LEADS_REGIONS_FILE`, `LEADS_OUTPUT_DIR` | `config/…`, `outputs` | Other files; a relative path is relative to the project folder |

Command-line options (`--model` and the others) override `.env` for one run.

**Choosing the model.** In our comparison (12 companies, 3 runs per model,
[docs/EVALUATION.md](docs/EVALUATION.md)), `qwen3.8-flash` found clearly more decision-makers and
`gemma4-31b` was faster and steadier. Neither model produced a single fabricated contact value.

## Troubleshooting

`python main.py --check` finds most problems. The common ones:

| Message | What to do |
|---|---|
| *the .env file is missing* | `cp .env.example .env`, then add your key |
| *LEHMUS_API_KEY … is still the example value* | Replace `your-lehmus-api-key-here` in `.env` with your own key |
| *Lehmus API not reachable* | Connect to the University VPN; check `LEHMUS_BASE_URL` |
| *Lehmus rejected the API key (HTTP 401)* | Copy the whole key into `.env` again, without spaces or quotes |
| *Model … did not answer* | Choose another model (`python main.py --list-models`); a model can be down on Lehmus for a while |
| *missing packages: …* | Activate the virtual environment, then `pip install -r requirements.txt` |
| *PRH open data API not reachable* | The company search needs PRH. Check the internet connection or try again later (maintenance breaks happen) |
| *Tax open data not reachable* | Check the connection, or set `LEADS_USE_TAX_DATA=false` and remove `min_taxable_income_eur` |
| *unknown region* | Add the region and its municipalities to `config/regions.toml` |

## Agents

| Agent | Role | Tools |
|---|---|---|
| LeadSupervisor | Plans the job, delegates to the specialists, checks progress, exports the list | the four specialists (agents as tools), `get_progress`, `export_leads` |
| CompanyFinder | Fetches the companies of the search definition live from PRH and the tax data, shortlists the best | `search_companies`, `check_prh`, `shortlist_companies`, `get_company` |
| ContactResearcher | Finds decision-makers' work contacts on company websites and official documents | `get_company`, `check_prh`, `fetch_page`, `record_contact`, `record_no_contact` |
| FinanceAnalyst | Records public financial facts (taxable income, VAT and employer registration), or "not available" instead of a guess | `get_registry_financials`, `record_financials` |
| LeadScorer | Applies the human-defined criteria (computed in code) and explains each score | `get_criteria`, `score_lead`, `record_rationale` |

## How it works

**Orchestration pattern: supervisor (hierarchical / orchestrator–worker) with concurrent
sub-tasks.** The LeadSupervisor has no data tools of its own. It calls the four specialists as
tools and can call several at once, for example contact research for three batches of companies
and the finance work in parallel. The specialists never talk to each other. Each one writes its
verified results into a shared **lead store**, and the supervisor reads the progress from there.

Because all results live in the lead store, a run can recover: if the supervisor stops before
exporting (a model sometimes ends its turn early), the workflow restarts it from the current
progress, at most twice, instead of starting over.

**Guardrails in code, not only in prompts:**

- The search definition is enforced by the tools: the AI cannot choose another field or area.
- A contact is accepted only if its name, title, e-mail and phone appear on a page that was
  actually fetched in this run. A "decision-maker" needs a real decision-maker title next to the
  name (toimitusjohtaja, omistaja, yrittäjä, a johtaja title, *tj*); unit and team leaders are
  recorded as other contacts. At most two contacts per company, no duplicates.
- Financial figures must match the registry.
- Scores are computed in code from the criteria file; the model only explains them.
- Web access: http(s) only, private and local addresses blocked (also after redirects),
  robots.txt respected, a page budget per run, page text treated as untrusted data.

## Data sources

All company data is fetched again in every run from official open data. Nothing is read from a
stored company list.

- **PRH open data API** (`avoindata.prh.fi/opendata-ytj-api/v3`, free, no key): every company whose
  main business line is in the chosen industries, with its status (active, bankrupt, in
  liquidation…), company form, registration date, website, address, and VAT and employer
  registration. Inactive companies are never shortlisted. Contains data from the Finnish Patent
  and Registration Office (PRH), licensed under CC BY 4.0.
- **Tax Administration open data** (`vero.fi/avoindata`, free): the newest yearly file of public
  corporate income tax data gives each company's taxable income and home municipality. The page is
  read in every run and the newest file is chosen; the file (about 27 MB) is kept in
  `outputs/.cache/` and downloaded again only when the server says it has changed. Licensed under
  CC BY 4.0. Revenue is not in public open data, so it is recorded as "not available".
- **Company websites and their official documents** (HTML, PDF and Word): the contact page first.
  If it names no decision-maker, the privacy policy (tietosuojaseloste, rekisteriseloste) and the
  self-monitoring plan (omavalvontasuunnitelma) that care providers must publish. Each contact
  records which kind of source it came from. Whether a company's website works is decided by
  actually opening it.

## Tests and evaluation

```bash
python -m pytest -q              # unit tests + end-to-end smoke test (no network, no API key)
python -m tests.offline_demo     # a full run against a scripted mock model and fake websites
python -m eval.run_eval --runs 3 # success criteria SC2-SC5 on Lehmus; writes the SC1 sheets
python -m eval.run_eval --score-sheet outputs/verify_SC1_run1_....csv   # SC1 after manual checking
python -m eval.compare_models --models gemma4-31b qwen3.8-flash --companies 12 --runs 3
python -m eval.compare_models --models gemma4-31b+qwen3.8-flash --runs 3   # supervisor+workers
python scripts/check_lehmus.py   # tests every Lehmus model with a tool call
```

`compare_models` gives every model the same companies (the N largest by taxable income in the
search area) and writes a comparison table (`outputs/compare_*.md`) and SC1 sheets that show the
source text around each contact, for manual checking.

The mock model (`tests/mock_lehmus_server.py`) is **not** a language model. It replays a fixed
plan, so everything except the model can be tested offline: HTTP calls, agents as tools,
parallel calls, guardrails and exported files. It also tries to record a made-up e-mail address,
which the guardrail has to reject.

## Secrets and personal data

- **The API key lives only in `.env`**, which git ignores. `.env.example` keeps the placeholder.
- **`outputs/` is ignored by git**: run results contain real people's names and work contact details.
- **Pre-commit hook**: run `git config core.hooksPath .githooks` once in your clone. After that,
  every commit is checked: it refuses `.env` files and run outputs and stops if anything looks
  like an API key or token. The same scan on demand: `python scripts/make_submission.py --check`.
- **Course submission zip**: build it with the script, never by hand. It leaves out `.env`,
  `.venv` and `outputs/`, scans every file (also the text inside .docx/.pptx) and refuses to write
  the zip if it finds a secret:

```bash
python scripts/make_submission.py --out ~/Desktop/submission.zip \
    --extra "Final project report.docx" "AI Engineering - Agents.pptx"
```

## Project layout

```
main.py                    CLI entry point (also: --check, --list-models)
.env.example               every setting, explained (copy to .env)
config/search.toml         human-defined search (field, area, limits)
config/criteria.toml       human-defined rating criteria and weights
config/regions.toml        municipalities of each region
leadgather/agents.py       the five agents, their instructions and limits
leadgather/tools.py        the tools of each agent, with their guardrails
leadgather/workflow.py     runs one job (and restarts a supervisor that stopped early)
leadgather/store.py        shared lead store: verified findings and evidence
leadgather/web.py          guarded web fetching; HTML, PDF and Word text
leadgather/prh.py          PRH open data API client (companies)
leadgather/vero.py         Tax Administration open data (taxable income, municipality)
leadgather/registry.py     joins PRH and tax data in every run; search filters
leadgather/scoring.py      deterministic 1-100 scoring
leadgather/config.py       settings from .env, search and criteria files
leadgather/doctor.py       the setup check (python main.py --check)
leadgather/interactive.py  the questions before a run (model, criteria weights 0-10)
leadgather/tracing.py      console output and JSONL trace
eval/run_eval.py           evaluation of the success criteria
eval/compare_models.py     model comparison on the same companies
scripts/check_lehmus.py    tests every Lehmus model
scripts/make_submission.py secret scan and submission zip
tests/                     unit tests, smoke test, mock model, fake websites, mock PRH and tax data
docs/                      architecture diagram, how it works, evaluation
.githooks/pre-commit       blocks commits with secrets or run outputs
```
