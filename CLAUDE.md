# CLAUDE.md — rules for AI coding assistants in this repo

## Context
A 4-hour prototype. A Python pipeline reads EU Safety Data Sheet (SDS) PDFs and extracts 3 fields:
trade name (section 1.1), revision date (dd/mm/yyyy), hazard codes H/EUH (section 2.2).
Clear and easy to explain beats clever and complete. The human must be able to explain every line.

## How we work
- One block at a time, only when I say "start block N". Touch only the files the block names.
- Inside a block: ONE function + its unit test at a time.
  1. Say in ≤5 lines what you will write and why.
  2. Write the function and its test.
  3. Run `uv run ruff format . && uv run ruff check . && uv run pytest`.
  4. Show me the diff and the test result. WAIT for my "ok".
  5. Commit with a short message that says why (e.g. "Add revision date rule: label first, never print date").
- If a check fails: STOP and tell me. Never loosen a regex, add a special case, or edit a test to make it pass.
- If the design seems wrong, say so. Never change the design silently.
- Never write the README. I write it.

## Fixed file tree (no other files)
```
pyproject.toml  uv.lock  README.md  CLAUDE.md  TIMELOG.md  .env.example  .gitignore
data/input/            # PDFs, git-ignored
src/sds_extraction/    __init__.py cli.py pipeline.py pdf_reader.py sections.py rules.py llm.py schema.py logging_setup.py
eval/                  gold.json evaluate.py
tests/                 test_rules.py test_sections.py test_overlay.py test_llm_checks.py test_pipeline.py test_end_to_end.py
output/  logs/         # committed
```

## DO
- Python 3.11+, uv; `ruff format` + `ruff check` clean. Type hints on every function (with return type).
  Google-style docstrings on public functions. `pathlib.Path`. `encoding="utf-8"` on every file open and log handler.
- `logging.getLogger(__name__)`; never `print`, except the summary table in `cli.py` and `evaluate.py`.
- Log with context: document id, step, value, source text line. `logger.exception` inside `except`.
- Pydantic models for the output record and the LLM answer. Small pure functions (text in → value out), ≤30 lines.
- Label lists and regexes = UPPER_CASE module constants, compiled once, one example comment each.
- One document failing never stops the run: catch per document, status `failed`, continue.
- `import pymupdf` (not `fitz`). Plain `page.get_text()`. Never `sort=True`.
- LLM output is never used unchecked: every LLM value passes a code check against the source text.
- Secrets only from environment variables (`GEMINI_API_KEY`). Never read, print or log `.env` or the key.
- Same result every run: temperature 0, sorted file order, pinned versions.

## Tests
- Unit tests for every function: pytest, plain functions, made-up strings, name = behaviour
  (e.g. `test_revision_date_ignores_print_date`).
- One integration test: build a small synthetic PDF inside the test with pymupdf (a white box over a name
  + section 2.2 across a page break) and run the pipeline on it. No external files.
- One end-to-end test on `data/input` vs `eval/gold.json`; skip with a clear message if no PDFs are present.
- Tests never call the network and never need an API key. No mock libraries: test the pure LLM-check functions.

## DON'T
- No LangChain, LlamaIndex, agent frameworks, vector stores. No base classes, factories, plugins, own decorators.
- No async, threads, caching, retry libraries, config frameworks, Docker, CI, web server, UI.
- No new dependencies. Allowed: pymupdf, pydantic, google-genai, python-dotenv, pytest, ruff.
- No bare `except`, no `except: pass`, no `sys.exit` outside `cli.py`, no global mutable state, no magic numbers.
- No logic for one file, supplier or product (no supplier names, product names or file names in `src/`).
  No gold values in `src/`.
- No header/footer removal, OCR, CSV, or extra output fields.
- Never invent labels, warning codes, regulations or library functions. If unsure an API exists, say so
  and print one sample first.
- Never commit `.env`, `data/input/*.pdf`, or anything with a key. Check `git status` before every commit.

## Fixed vocabulary
- Status: `ok` · `needs_review` · `failed`.   `[]` = section found, no codes · `null` = could not extract.
- Warnings (only these): `overlay_detected` · `no_hazard_codes_in_2_2` · `section_1_1_not_found` ·
  `section_2_2_not_found` · `trade_name_not_found` · `revision_date_not_found` · `llm_failed` ·
  `llm_rejected:<field>` · `llm_disagrees:<field>` · `trade_name_from_llm`

## Done (per function)
ruff clean · pytest green · I saw the diff and said "ok" · committed.
