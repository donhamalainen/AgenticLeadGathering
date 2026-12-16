# Evaluation

## Success criteria

| | Criterion | Measure | Target |
|---|---|---|---|
| SC1 | Correct contact information | Share of companies whose result is fully correct: correct contact details, correctly labelled as decision-maker, other contact or not found | ≥ 95 % |
| SC2 | Correct financial information | Share of financial fields that are correct, or "not available" when the data truly does not exist | ≥ 95 % |
| SC3 | Trustworthy findings | Share of contact values found in their saved source; number of fabricated values | 100 %, 0 |
| SC4 | Traceable rating logic | Share of scores that can be recomputed from the criteria and the gathered data | 100 % |
| SC5 | Executable system | Runs that finish without an exception and export the lead list | 3/3 |

## How we measure

- `eval/run_eval.py` and `eval/compare_models.py` run the whole system on Lehmus and check
  SC2–SC5 automatically: financial values against the source data of the run, every contact value against its
  saved source text, and every score against a recomputation.
- SC1 needs a person. The scripts write a sheet per run with each contact and the source text
  around it; we compared every contact with its source by hand.
- For SC1, a "not found" result counts as correct only when no run with any model found a contact
  for that company.

## Model comparison (December 2026)

*Note:* these runs used a copy of the PRH and tax data saved on 2026-12-15 as the company source.
Since then the system fetches the company data live from PRH and the Tax Administration's open
data in every run. Contact research, guardrails and scoring, which this evaluation measures, did
not change.

Same 12 companies for every run (TOL 87/88, Pohjois-Pohjanmaa and Kainuu, the 12 largest by
taxable income), same criteria, three runs per model. One model was used for the supervisor and
all four specialists.

| | gemma4-31b | qwen3.8-flash |
|---|---|---|
| Successful runs (SC5) | 3/3 | 2/3 |
| Fully correct results (SC1), per run | 8/12, 8/12, 8/12 (67 %) | 11/12, 12/12 (92 % and 100 %) |
| Decision-maker found, mean | 5.0 / 12 | 8.5 / 12 |
| Decision-maker labels supported by the source | 15/15 | 17/17 |
| Best contact taken from a document | 1 | 4 |
| Financials correct (SC2) | 100 % | 100 % |
| Contact values found in the source (SC3) / fabricated values | 100 % / 0 | 100 % / 0 |
| Scores reproducible from the criteria (SC4) | 100 % | 100 % |
| Contact records rejected by the guardrails | 3 / 21 | 10 / 42 |
| Time per run (range) | 226–241 s | 535–785 s |
| Tool calls per run (mean) | 120 | 308 |

### Findings

- **No fabricated data.** Neither model produced a contact value that is not in its source. The
  guardrails explain why: most rejected records were Qwen's, which reformatted titles or tried an
  e-mail address that the page only showed as a pattern (`etunimi.sukunimi@…`). Rejected records
  never reach the lead list.
- **SC1 depends on the model.** gemma4-31b was consistent (the same five decision-makers in every
  run), but for companies without a registered website it tried only one or two .fi addresses, so
  it reported "not found" for four companies whose decision-maker is published online.
  qwen3.8-flash tried more address variants (.com and brand names) and read more documents.
- **Thoroughness has a cost.** Qwen used about 2.5 times as many tool calls, its run time varied a
  lot, and one run failed SC5: the supervisor ended its turn after delegating the research and
  never exported. The restart from the lead store ("Recovery" in
  [HOW_IT_WORKS.md](HOW_IT_WORKS.md)) was added after this run.
- **Conclusion:** qwen3.8-flash is the better researcher, gemma4-31b the more reliable
  coordinator. Both can be combined: `--supervisor-model gemma4-31b --worker-model qwen3.8-flash`.

### Fixes made during the evaluation

Earlier runs showed problems in our own code, not in the models. We fixed them before the final
comparison above:

- The PRH check accepted only 10 companies per call and dropped the rest silently (now 25, and
  missing companies from a fixed list are reported to the supervisor).
- PDF documents could not be read on one machine because a package was missing from the virtual
  environment (the run now stops with a clear message); Word documents were not supported.
- The short title *tj* was not accepted, and unit leaders with *johtaja* in the title were labelled
  decision-makers.
- A company's website found by the agent did not update the "website need" criterion, so such
  companies got too high a score.

## Reproducing

```bash
python -m eval.compare_models --models gemma4-31b qwen3.8-flash --companies 12 --runs 3
```

Results, sheets and traces go to `outputs/` (git-ignored because they contain personal data).
