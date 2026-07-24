# Profitability Pipeline (LocalStack)

Event-driven AWS data pipeline, run entirely locally, that answers one question:
**which Chinese-supplier products are profitable to resell on Amazon UK?**

Recreation of a production system that processed millions of SKUs — demonstrated
here on LocalStack at up to 100k+ SKUs, with real product data and no AWS account.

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
`make test` / `make test-e2e`, `SCALE=large make seed run-sources` (100k+ mode).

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
(stdlib + boto3). LocalStack is pinned to 4.9 (last fully-community line).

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
