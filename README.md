# sds-extraction

This repo extracts key information from Safety Data Sheets (SDS), the PDF files that suppliers send with their products.
It makes it easier for the company to know what kind of dangerous material it is dealing with.

## 1. What it does

This pipeline reads EU Safety Data Sheet PDFs and extracts three fields:

1. **trade name**, from section 1.1
2. **revision date**, from the header of page 1, written as dd/mm/yyyy
3. **hazard codes** (H and EUH), from section 2.2

In short, the flow is:

```
read pages → cut 1.1 / 2.2 / header → rules → overlay check → (LLM + checks) → status → records + manifest
```

Rules extract all fields.
The overlay check finds a name that is hidden under a white box (a "stamped" PDF) and keeps both names.
An optional LLM reads the same text as a second reader, and code checks its answer against the PDF text.
Each document gets a status: `ok`, `needs_review` or `failed`.

## 2. How to run

First copy the 3 PDFs into `data/input/`. They are not in the repo.

```bash
uv sync
uv run sds-extract --llm none --output-dir output/rules_only
uv run pytest
```

To also run the LLM, copy `.env.example` to `.env` and add your `GEMINI_API_KEY`:

```bash
uv run sds-extract --llm gemini --output-dir output/with_llm
uv run python eval/evaluate.py --records output/with_llm/records.jsonl --report output/with_llm/eval_report.md
```

Each run writes `records.jsonl` (one record per PDF) and `run_manifest.json` to its output folder,
and a log file to `logs/`.

If something is missing, the run stops: exit code 2 = no API key, exit code 3 = no PDFs in `data/input/`.
Tests need no PDFs and no API key; without PDFs the end-to-end test is skipped.

## 3. Results

| file | status | trade name | alternative name | revision date | hazard codes |
|---|---|---|---|---|---|
| assSDS-120636860 | needs_review | GRF SILICONE S-200 TR CQ 300ML*12 L001 | Super Silicone Kitchen | 15/07/2026 | EUH208, EUH210 |
| assSDS-123006278 | ok | Kroon-Oil Fuel Optimix 2T | – | 21/07/2026 | H224, H304, H315, H336, H411 |
| assSDS-128374293 | needs_review | BIS CONTACT KIT TR BD 100ML*6 NLFR | BISON KIT TRANSPARANT | 20/04/2026 | H225, H319, H336, EUH066 |

- **12 of 12 fields match** the hand-checked gold file (`eval/gold.json`), with and without the LLM.
  See `output/rules_only/eval_report.md` and `output/with_llm/eval_report.md`.
- **Why 2 × `needs_review`:** both PDFs are stamped. A white box hides the original name and a new name
  is printed on top. I keep the visible name as `trade_name`, the hidden one as `trade_name_alternative`,
  and flag the record (`overlay_detected`) so a person can decide.
- **The LLM** gives the same date and codes for all 3 documents. On the 2 stamped documents it gives the
  hidden name, because it reads text only and cannot see the white box. Only the overlay check sees it.
- 3 documents = a smoke test, not an accuracy estimate.

## 4. Decisions and assumptions

### Decisions

| Decision | Why |
|---|---|
| Rules extract the fields. The LLM is only a second reader. | Rules are free, fast and easy to test. The LLM can catch what rules miss, but it never overrules them. Its answer is used in one case only: the rules found no trade name (warning `trade_name_from_llm`). |
| Every LLM answer is checked by code. | The name must be in section 1.1, the codes must be in section 2.2, and the date must be a real date in the header. If not, the answer is rejected (`llm_rejected:<field>`). |
| When a white box hides the trade name, I keep both names. | The visible name goes to `trade_name`, the hidden one to `trade_name_alternative`, and the status is `needs_review`. One setting (`PRIMARY_TRADE_NAME`) switches the order. If nothing is printed on top of the box, the hidden name is used and the record is still flagged. |
| H and EUH codes are extracted, P codes are not. | P codes are precautions (what to do), not hazards. The brief asks for H and EUH codes from section 2.2. |
| Letter suffixes stay part of the code (`H360FD`, `H350i`). | The brief says `H` + 3 digits, but the suffix is part of the official code. Dropping it changes the meaning. Only fixed suffixes are kept (F/D forms on H360/H361, `i` on H350). |
| A code is exactly 3 digits and may be glued to the next word. | Some PDFs print `H225Licht`, which gives `H225`. `H2250` is not a code. |
| Section 2.2 ends at the 2.3 heading (or the next RUBRIEK heading). If neither is found, the field is `null`. | Never "read to the end of the document": codes from sections 3–16 must not leak into 2.2. |
| Trade name: the text after the first trade-name label in 1.1, copied exactly. | 7 labels (NL, EN, DE, FR). The value may be on the next line (table layout). An empty value, a UFI code or a value without letters is rejected. |
| Revision date: only the date after a revision label, in the page-1 header. | Never the print date or issue date, and no "take any date" fallback. A wrong date is worse than no date. Output is always dd/mm/yyyy. |
| `[]` and `null` mean different things. | `[]` = section 2.2 found, no codes in it. `null` = the field could not be extracted. |
| Status: `failed` if a field is `null`, `needs_review` if there is any warning, else `ok`. | A person only looks at the records that need it. "No codes in 2.2" also goes to review: it can mean a code format the rule misses (`H 225`), and a false alarm is better than a missed hazard. |
| Every value keeps its evidence. | The record stores the source line of the name, the stamp (if any), the date text and the lines with the codes, so a reviewer can check each value. |
| The run manifest counts LLM requests, tokens and the estimated cost. | To compare rules only vs rules + LLM. Cost uses the paid list price ($0.25 / $1.50 per 1M input / output tokens); the free tier costs $0. |
| PyMuPDF to read the PDFs. | It gives the paint order, which is needed to find the hidden name. It is AGPL, so production needs a licence or another library (e.g. pdfplumber, MIT), and the overlay check would then need to be rebuilt. |

### Assumptions

| Assumption | Why I think so | If it is wrong |
|---|---|---|
| The SDS follows the EU numbering (1.1, 2.2, 2.3). | EU law (REACH, Annex II) fixes the 16 sections. | The section is not found, the field is `null`, status `failed`. |
| The product's hazard codes are only the ones in section 2.2. | The brief says 2.2. Sections 3 and 16 list codes of single ingredients. | Extra codes from other sections would be wrong. |
| The revision date is in the first 15 lines of page 1, right after its label. | True for all 3 documents (lines 3–5). | The date is `null` and the record is `failed`, so it is visible. |
| Dates are day first, with a 4-digit year. | All 3 documents are European. | A US-style date would be read wrong. ISO (`2026-04-20`), month names and 2-digit years give `null`. |
| A stamp is a pure-white, fully opaque box drawn on page 1, and its hidden or visible text equals the name in 1.1. | This is how both stamped documents are made. | Other stamping (an image, an almost-white box, page 2) is missed **silently**: the hidden name is used and the status is `ok`. |
| Page headers and footers have no hazard codes. | True for all 3 documents. | A code from a header could be added wrongly (duplicates are removed). |
| The PDFs have a text layer (not scans). | True for all 3 documents. | All fields are `null`; this needs OCR. |
| One PDF is one product. | True for all 3 documents. | A multi-product SDS would need more than one record. |
| SDSs are not secret, so sending small parts to a cloud LLM is OK for a prototype. | Suppliers must give the SDS to every customer. Only the header, 1.1 and 2.2 are sent. | Run the LLM inside the company's own cloud, or turn it off (`--llm none`). |

## 5. Questions for stakeholders

1. **Which name should master data hold when a stamp covers the supplier's name: the visible one or the hidden one?**
   This is the biggest open decision. Today I use the visible name and flag the record `needs_review`;
   one setting (`PRIMARY_TRADE_NAME`) switches it.
2. **Which date formats must be supported?** ISO (`2026-04-20`), month names, 2-digit years?
   Today these give `null` (status `failed`), so nothing wrong is written, but the record needs a person.
3. **Should letter suffixes stay (`H360FD`, `H350i`), or be stripped to the brief's `H` + 3 digits?**
   I keep them because they change the meaning of the code. This is the one place where I knowingly differ from the brief.
4. **When a section has no clear end, should the record fail (today), or should we take a best guess and flag it?**
   Today the field is `null`, so codes from later sections can never leak in.
5. **How many SDSs per month, and where do the records go (PIM / master data, which format)?**
   The volume decides whether LLM cost and speed matter (today about $0.33 per 1,000 documents, and about 1–3 s per document with the LLM vs under 0.3 s without).
6. **What is the "revision date" when an SDS lists several versions?** Is the latest revision always the right one?

## 6. Known limitations

- **Only 3 documents.** 12 of 12 is a smoke test, not an accuracy estimate. Each rule has seen only
  3 headers, 3 sections 1.1 and 3 sections 2.2.
- **Digital PDFs only.** Scanned PDFs have no text layer, so every field is `null`. This needs OCR.
- **Fixed label lists.** Trade-name labels in NL, EN, DE, FR; revision-date labels in NL, EN, DE.
  A supplier who uses another label gets `null` until the label is added.
- **Only the first match counts.** If the first trade-name or revision label has a broken value,
  the rule does not look for a second one: the field is `null`.
- **The overlay check has a blind spot.** It only finds a pure-white, fully opaque box drawn on page 1
  whose text equals the name in 1.1. Other stamping methods are missed **silently**: the hidden name
  is used and the status is `ok`.
- **Page headers and footers are not removed.** Section 2.2 can run across a page break, so footer text
  sits inside the slice. It is harmless today (no codes in footers), but not guaranteed.
- **The LLM is not fully repeatable.** Temperature 0 makes answers stable, not guaranteed. The model
  can also be retired by the provider (one older Gemini model already returned "no longer available").
- **The cost is an estimate.** It uses today's list price; prices change, and the free tier costs $0.

**Known edge cases** (found in review, not fixed yet; none of them occurs in the 3 documents):

- **Previous revision date wins.** A label like `Vorige revisiedatum: 01.01.2024` before `Revisiedatum: 20.04.2026`
  gives the old date, because it contains a revision label and the first match counts.
- **A bare `2.2` line can open section 2.2.** For example a version number `2.2` alone in a header table cell;
  codes from section 2.1 would then leak into the result.
- **Label with spaces.** `Handelsnaam / benaming: Foo` gives the trade name `/ benaming: Foo`
  (only `Handelsnaam/benaming` without spaces is known).
- **UFI inside the name.** A UFI is rejected only when it is the whole value; `Foo 2T UFI: F880-...`
  or an empty label followed by a `UFI:` line keeps the UFI text.
- **Codes glued after a word or code** (`ontvlambaarH225`, `H225H319`) are missed. Codes written with a space
  (`H 225`) are missed too; an empty code list now goes to `needs_review`, so this is no longer silent.
- **Evaluation and tests.** `eval/evaluate.py` counts a missing record as a match where the gold value is `null`
  (no effect on today's 12 of 12), and the `PRIMARY_TRADE_NAME = "hidden"` switch has no test yet.

## 7. Run details

All values come from `output/with_llm/run_manifest.json` (final run).

| Item | Value |
|---|---|
| LLM | `gemini-3.1-flash-lite` (Google Gemini API, cloud; no GPU needed) |
| Settings | temperature 0, max 1,024 output tokens, 60 s timeout, no retry, prompt version `v1` |
| Code version | pipeline `0.1.0`, git commit `bb994de` (recorded in each manifest) |
| Platform | Windows 11, Python 3.13.5 (needs 3.11+), PyMuPDF 2.2, Pydantic 2.14.4, google-genai 3.9.0; all versions pinned in `uv.lock` |
| Context window | model limit 1,048,576 input tokens; we send 520–1,039 tokens per document (about 0.1 %) |
| Usage (3 documents) | 3 requests, 0 failed, 2,519 input + 236 output tokens |
| Cost | $0.000984 per run, about $0.33 per 1,000 documents (paid list price: $0.25 / $1.50 per 1M input / output tokens; the free tier costs $0) |
| Time per document | 0.05–0.3 s rules only, about 1–3 s with the LLM (the API speed varies per run) |

**Prompt design, in 4 lines:**
1. The system prompt repeats the rule definitions (which label, which section, no print date, no P codes, never guess).
2. The user message holds only the page-1 header, section 1.1 and section 2.2, each under its own `===` delimiter, not the whole PDF.
3. A JSON schema (`response_schema`) forces the shape of the answer: `trade_name`, `revision_date`, `hazard_codes`.
4. Code checks every value against the source text before it is stored; the schema guarantees the shape, not the truth.

## 8. Logs

Each run writes one log file: `logs/run_<run_id>.log` (UTF-8). The console shows INFO; the file also keeps
DEBUG lines (the cut sections, every white box found, the raw LLM answer). Every line names the document and the step:

```
2026-12-12 17:09:03,095 INFO pipeline doc=assSDS-120636860 step=llm model=gemini-3.1-flash-lite latency=1.0s input_tokens=520 output_tokens=63 cost_usd=0.000225
```

To investigate one document, search for `doc=<id>` and follow the steps: `slice` → `overlay` → `llm` → `record`.
If a document crashes, the log shows `step=process failed` with the full stack trace; that record is `failed`
and the run goes on. The API key is never logged.

## 9. How I used AI

I used AI assistants (Claude) in three ways:

1. **Planning and learning.** Before coding, I used it to understand SDS documents and to make a plan. I made the decisions myself.
2. **Writing code.** An AI coding assistant wrote the code, following a rules file (`CLAUDE.md`) with my coding rules: one function and its unit test at a time, logging, no over-engineering.
3. **Review.** After the build, a separate AI session reviewed the whole repo. It found 5 problems that the tests did not catch (for example, an empty input folder gave an empty result without any error). I fixed them one by one.

How I checked the output:

- I read every diff before each commit (one function per commit, see the git history).
- `ruff` and `pytest` ran before every commit.
- I typed the gold values in `eval/gold.json` myself, by reading the PDFs. Result: 12 of 12.
- I ran the pipeline on a fresh clone of the repo.

The Gemini model inside the pipeline is a separate thing: it is part of the solution, not a coding assistant.

## 10. Next steps

In order of value:

1. **Measure on a real sample.** Label 50–100 SDSs from different suppliers and languages, and report accuracy per field.
   `eval/evaluate.py` already does this; only the gold file needs to grow.
2. **Settle the stakeholder questions** (section 5). Most answers are one setting or one label list.
3. **One config file.** Once the questions and assumptions are verified, move all settings and thresholds
   (labels, `PRIMARY_TRADE_NAME`, overlay thresholds, model, prices, folders) from the code into a single
   config file, so they can change per deployment without touching the code.
4. **A review queue for `needs_review`.** Show the evidence next to each value, and save the reviewer's correction as a new gold value.
5. **More labels and languages**, each with a unit test.
6. **Wider stamp detection.** Also catch images and almost-white boxes, and look beyond page 1.
7. **OCR for scanned PDFs**, so they do not end as `failed`.
8. **CI.** Run `ruff`, `pytest` and `evaluate.py` (exit 1 on any mismatch) on every change.
9. **Run the LLM inside the company's own cloud** (or a local model) if supplier documents may not leave it.
