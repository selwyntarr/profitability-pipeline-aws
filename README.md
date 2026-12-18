# Profitability Pipeline (LocalStack)

Event-driven AWS data pipeline, run entirely locally, that answers one question:
**which Chinese-supplier products are profitable to resell on Amazon UK?**

Recreation of a production system that processed millions of SKUs — demonstrated
here on LocalStack at up to 100k+ SKUs, with real product data and no AWS account.

> ### ⚠️ This is a recreation, not the delivered system
>
> It reproduces the **architecture** — event-driven ingestion, multi-source
> normalisation, streams, dead-letter handling, infrastructure as code — and
> deliberately **not** the two things that were specific to the client:
>
> - **The profitability computation.** The client's scoring model — their cost
>   components, thresholds, weightings and decision rules — is their commercial
>   IP and is not reproduced here. What ships in this repo is a generic,
>   openly-documented landed-cost model written for demonstration. It is
>   plausible, it is fully tested, and it is not theirs.
> - **The enrichment integrations.** Production enriched supplier data with the
>   **Amazon Selling Partner API** (real fee estimates) and **Keepa** (price
>   history, sales rank, demand). Both are replaced here by deterministic local
>   mocks that return the same response shapes, so the scoring path is exercised
>   end to end without paid credentials or a live marketplace account.
>
> Supplier costs are likewise synthesised rather than real. The engineering is
> the point; the numbers are stand-ins, and are labelled as such throughout.

**📋 Full project report (source of truth): [docs/report.html](docs/report.html)** —
capabilities, architecture, profitability model, ops runbook, design decisions.

```
scrape (books.toscrape.com) ─┐
email (.eml attachments) ────┼─► S3 raw ─► ingest λ ─► DynamoDB products
supplier API (EventBridge) ──┘                             │ stream
                                mock Keepa + Seller API ◄─ profitability λ ─► SNS new-BUY
                                                           ▼
                                          DynamoDB profitability ─► FastAPI ─► React dashboard
```

## Quickstart

Prereqs: Docker, Python 3.12+, Node 20+, Terraform.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
make demo            # up → deploy (tflocal) → seed real data → fire all 3 sources
make dashboard       # FastAPI :8500 + web :5173  (login demo / demo123)
```

Useful targets: `make stats` (throughput), `make redrive` (replay DLQs),
`make test` / `make test-e2e`, `make lint` (Ruff, same pinned version as CI),
`SCALE=large make seed run-sources` (100k+ mode).

## What's inside

- **3 sources, 3 dirty schemas** → one canonical record (FX→GBP, unit parsing,
  EAN validation, rejects quarantined to S3 with reasons)
- **Real data**: streamed slice of Open Food Facts (real EANs) + genuine scrape;
  supplier FOB costs are synthesized from retail (stated openly — open datasets
  don't carry supplier costs)
- **Scoring**: landed cost (freight/duty/import VAT) + real-fee estimates +
  returns/storage allowances → margin, ROI, breakeven, capital @ MOQ →
  BUY / WATCH / SKIP / NO_DATA with the deciding rule stored
- **Multi-supplier dedup** by EAN (cheapest landed wins), **SNS alerts** on new
  BUYs, **SQS DLQs** with redrive, EventBridge scheduling
- **Dashboard**: React + Radix, demo login, server-side search/filter/sort,
  cost-waterfall drawer, pipeline health page, light/dark

Infra is Terraform applied via `tflocal`; Lambdas are dependency-free
(stdlib + boto3). LocalStack is pinned to 4.9, the last
fully-community line: 2026.x images require an auth token.

## Layout

| Path | |
|---|---|
| `infra/` | Terraform: S3, DynamoDB (+streams/GSIs), Lambdas, EventBridge, SQS, SNS |
| `lambdas/` | api_poller, ingest, profitability |
| `shared/pipeline_shared/` | normalizers, FX, profitability math (pure, tested) |
| `mocks/` | Keepa, Seller API, supplier API (FastAPI, deterministic) |
| `sources/` | scraper + email inbox tooling |
| `seed/` | real-data preparation (`--scale demo\|large`) |
| `dashboard/` | FastAPI API + React/Radix web app |
| `docs/report.html` | **the full project report** |

## Scanned price lists

One supplier sends crooked, faint scans. `make compare-scans` makes some, reads them
with Tesseract and with a small vision model
([PaddleOCR-VL](https://huggingface.co/mlx-community/PaddleOCR-VL-1.6-4bit)), and prints
how many fields each got right. Everything runs on this computer, and no image leaves it.

```bash
brew install tesseract
.venv/bin/pip install -r sources/scan_reader/requirements.txt
.venv/bin/hf download mlx-community/PaddleOCR-VL-1.6-4bit   # once, about 700 MB
make compare-scans
```

The model needs an Apple silicon Mac. After the download, no network is used.

- **Scans:** made from `data/offers/email_scan.csv` if it exists, otherwise from the
  made-up products in `sources/scan_reader/example_products.csv`. They are the same on
  every run, and each page has one unit price too smudged to read.
- **Row check:** unit price × pack size must equal the printed pack price, and the unit
  price must be between 0.10 and 5,000. A row that fails, has an
  unreadable price or repeats an item number gets `needs_review`. If only the unit price is unreadable, pack
  price ÷ pack size is suggested, still marked for review. A row with no
  usable price, or with any other value missing, is reported as a problem. A misread name can't be caught, and a misread weight is
  only caught if it is outside 0.010 to 100 kg.
- **Missing rows:** each page prints how many items it has. If the reader returns a
  different number of rows, or the count can't be read, that is reported as a problem.
- **Scores:** saved under `scans` in `data/reports/accuracy.json`. A field counts only if
  it is exactly right, including the spaces and punctuation in names. "name, ignoring
  spaces" was added after the first results were seen, and isn't in the totals. Seconds per
  page leave out the time to load the model.
- **Saved answers:** the model's answers are kept in `data/scans/answers/`, by image. With
  no saved answer and no model, Tesseract reads the page and a message says so.

`read_scan(pdf_path)` in `sources/scan_reader/read_scan.py` returns the rows and the
problems.
