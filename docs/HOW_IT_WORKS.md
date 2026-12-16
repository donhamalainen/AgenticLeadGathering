# How it works

## One run, step by step

1. `main.py` reads the search definition (`config/search.toml` plus command-line options) and the
   rating criteria (`config/criteria.toml`) and starts `workflow.run_job`.
2. The **LeadSupervisor** gets the job and the rules. It has no data tools: it plans, delegates and
   checks progress.
3. **CompanyFinder** calls `search_companies`, which fetches the data live: every company of the
   chosen industries from the PRH open data API (all result pages), joined with the newest
   corporate income tax file of the Tax Administration (taxable income and home municipality).
   The tool keeps only active companies inside the search definition; the agent picks the most
   promising ones and shortlists them.
4. The supervisor reads the shortlist with `get_progress` and delegates, in parallel:
   - **ContactResearcher**, at most three companies per call, several calls at once;
   - **FinanceAnalyst** for the financial facts.
5. When every lead has a contact status and financials, **LeadScorer** scores each lead with the
   criteria (computed in code) and writes a short rationale.
6. The supervisor calls `export_leads` and writes a short summary for the salesperson.

## Orchestration pattern

**Supervisor (hierarchical, orchestrator–worker) with concurrent sub-tasks.** The specialists are
agents used as tools (`Agent.as_tool()` in Microsoft Agent Framework). The supervisor can call
several of them in one turn, and the framework runs those calls concurrently.

The specialists do not talk to each other. Each writes its verified results into a shared
**lead store** (a blackboard), and the supervisor reads the progress from there. That keeps
every specialist small and focused, and it means the system state never depends on what a
model remembers.

**Recovery.** A model sometimes ends its turn before the job is finished (for example it writes
"let me check the progress" and stops). Because all results are already in the lead store, the
workflow restarts the supervisor from the current progress, at most twice, with an explicit
"do not start over" instruction. Nothing that was already verified is lost or repeated.

**Limits.** Every agent has limits on model iterations and tool calls, and the web fetcher has a
page budget per run, so a confused model cannot loop forever or crawl the web.

## Data, fetched in every run

| Source | What it gives | How |
|---|---|---|
| PRH open data API (YTJ) | Companies of the industries, status, company form, registration date, website, address, VAT and employer registration | `GET /companies?mainBusinessLine=<TOL>&page=<n>`, all pages, 4 requests at a time, retries on errors |
| Tax Administration open data | Taxable income, tax year and home municipality | The open data page is read, the newest yearly CSV is chosen and checked with ETag / Last-Modified; the 27 MB file is downloaded again only when it has changed |
| Company websites | Contacts, website status | Guarded fetching (below) |

A company's municipality is its home municipality in the tax data; if it is not in the tax data,
the post office of its PRH address. Regions and their municipalities are in `config/regions.toml`.

## Guardrails

The important rules are enforced in code, so they hold whatever the model does.

| Risk | Guardrail |
|---|---|
| The AI picks another field or area | `search_companies` and `shortlist_companies` accept only the human's industries, regions, municipalities and filters |
| Inactive companies | Companies that PRH reports as ended, bankrupt, in liquidation or restructuring are rejected |
| Made-up contacts | `record_contact` accepts a name, title, e-mail or phone only if it appears on a page fetched in this run (e-mail obfuscation such as `(at)` is undone first) |
| Wrong "decision-maker" label | The title must be next to the person and be a decision-maker title: toimitusjohtaja, omistaja, yrittäjä, perustaja, osakas, hallituksen puheenjohtaja, a johtaja title, or *tj*. Unit and team leaders (yksikön johtaja, esihenkilö, vastaava) are other contacts |
| Contact spam | At most two contacts per company, no duplicates; a decision-maker replaces a less useful contact |
| Wrong financial figures | `record_financials` must match the values fetched from the tax data and PRH in this run |
| Untraceable scores | Scores are computed in code from `config/criteria.toml`; the breakdown is saved with every lead |
| Prompt injection from web pages | Page text is returned as data, the agent instructions say so, and the tools above do not trust the model's claims |
| Server-side request forgery | Only http(s); private, local and link-local addresses are blocked, also after redirects |
| Politeness | robots.txt is respected; per-run page budget; timeouts; size limits for pages and documents |
| Secrets | The API key is read from `.env` only; the pre-commit hook and the submission script block keys |

## Scoring

Each criterion in `config/criteria.toml` has a weight, the data field it uses and the points per
value (bands for numbers, a map for categories, and a value for missing data). The score is

```
score = 1 + 99 × Σ(weight × points) / Σ(weight)
```

so it is always 1–100 and can be recomputed by hand from the saved breakdown. Changing the
criteria changes the ranking without touching the code.

## Sources of contact information

The ContactResearcher always opens the company's contact page first. It also gets
`decision_maker_snippets`: text around titles such as *toimitusjohtaja* from the whole page,
because long pages are cut for the model. If no decision-maker is named there, it reads official
documents on the same site:

- the privacy policy or register description (tietosuojaseloste, rekisteriseloste), which names
  the controller's contact person;
- the self-monitoring plan (omavalvontasuunnitelma), which care providers must publish and which
  names the responsible person.

Documents can be HTML, PDF or Word (.docx). Every contact records its source URL and source type,
and the full text of every source is saved in `evidence_*.json`.
