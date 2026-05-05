# MiMo Orbit Douyin Agent

An application-ready project package for a browser-driven Douyin content analysis and Buyin product selection workflow.

This repository packages a real workflow that was already used to:

- collect Douyin account and work-page artifacts
- analyze shot changes for short videos
- inspect Buyin candidate products from the selection page
- score products with deterministic rules
- export JSON, Markdown, CSV, and Chinese Excel reports
- optionally send shortlisted candidates to an LLM for a second review

## Why this project exists

The manual workflow for Douyin commerce research is repetitive:

1. open account pages and product pages
2. copy titles, tags, sales, commission, and shop data
3. decide whether a product is worth testing
4. organize evidence for later review

This project turns that into a semi-automated agent workflow. It uses browser automation to capture data, applies scoring rules to rank candidates, and supports an optional LLM review step to produce a decision memo.

## Real sample evidence in this repo

The `examples/` and `assets/` folders contain real outputs from prior runs:

- `sample_account_manifest.json`: account crawl output with `29` visible works
- `sample_shot_analysis.json`: shot-cut estimates for sampled videos
- `sample_buyin_run.json`: Buyin selection run with `6` candidates
- `sample_buyin_report.md`: exported Markdown report
- `assets/*.png`: page screenshots and visual artifacts

From the sample Buyin run:

- total candidates: `6`
- fit: `5`
- trial: `1`
- cautious: `0`
- detail API partial success: `2`
- detail API unstable: `4`

## Repository layout

```text
assets/      screenshots and visual evidence
docs/        Chinese application text and evidence checklist
examples/    sample run artifacts
prompts/     LLM review prompt
src/         automation and report scripts
```

## Core modules

- `src/buyin_short_video_agent.py`
  Connects to an existing Chromium CDP session, reads Buyin selection cards, scores candidates, probes detail pages, and exports run artifacts.

- `src/build_buyin_excel_report_cn.py`
  Converts exported run data into a Chinese Excel workbook for manual review.

- `src/llm_review.py`
  Sends shortlisted candidates to an OpenAI-compatible chat-completions endpoint for a second-pass product review.

## Quick start

### 1. Install dependencies

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
```

### 2. Attach to a logged-in Chromium session

The Buyin collector expects a Chromium instance exposed through CDP at:

```text
http://127.0.0.1:9223
```

### 3. Run first-pass product selection

```powershell
python src/buyin_short_video_agent.py `
  --limit 6 `
  --selection-batches 1 `
  --detail-probe-limit 3 `
  --stop-after-unstable 2 `
  --detail-wait-ms 25000 `
  --detail-max-attempts 3
```

### 4. Build the Chinese Excel review file

```powershell
python src/build_buyin_excel_report_cn.py `
  E:\path\to\buyin_report.xlsx `
  --output E:\path\to\buyin_report_cn.xlsx
```

### 5. Run optional LLM review

Set the environment first:

```powershell
$env:LLM_BASE_URL="https://your-openai-compatible-endpoint/v1"
$env:LLM_API_KEY="your_api_key"
$env:LLM_MODEL="your-model-name"
```

Then run:

```powershell
python src/llm_review.py `
  --input examples\sample_review_input.json `
  --output review_output.md
```

If you only want to inspect the prompt without calling an API:

```powershell
python src/llm_review.py --input examples\sample_review_input.json --dry-run
```

## Notes

- The browser collector is designed for a logged-in environment and dynamic pages, so page instability and anti-bot behavior are expected edge cases.
- The first-pass scorer is deterministic on purpose. The LLM stage is optional and is meant to improve prioritization and explanation quality, not replace structured extraction.
- This repository is intentionally focused on a practical operator workflow rather than a benchmark toy example.
