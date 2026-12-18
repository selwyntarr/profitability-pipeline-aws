# Profitability Pipeline (LocalStack)

Event-driven AWS data pipeline, run entirely locally, that answers one question:
**which Chinese-supplier products are profitable to resell on Amazon UK?**

Recreation of a production system that processed millions of SKUs — demonstrated
here on LocalStack with about 1,000 real products and no AWS account.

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
supplier website (scraper) ──┐
email (Excel, PDF, scans) ───┤
supplier API (EventBridge) ──┼─► S3 raw ─► ingest λ ─► DynamoDB products
file drop (semicolon CSV) ───┘                             │ stream
                S3 shop catalogue, mock Keepa ─► profitability λ ─► SNS new-BUY
                          + mock Seller API         ▲ stream │
                                                    │        ▼
                                 DynamoDB decisions ┘   DynamoDB profitability
                                          ▲                  ▼
                                          └── FastAPI ◄─► React dashboard
```

## Quickstart

Prereqs: Docker, Python 3.12+, Node 20.19+ or 22.12+, Terraform, `zip`.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
(cd dashboard/web && npm ci)
make demo            # seed real data → up → deploy Lambdas and the shop catalogue → fire every source
make dashboard       # FastAPI :8500 + web :5173  (login demo / demo123)
```

`make deploy` repackages the Lambdas and uploads the shop catalogue every time, so run it
again after changing `lambdas/`, `shared/`, `config/` or the catalogue. It needs `make seed`
to have run once.

Useful targets: `make stats` (throughput), `make redrive` (replay DLQs),
`make test` / `make test-e2e`, `make lint` (Ruff, same pinned version as CI),
and one command per source: [website, API and file drop](#website-api-and-file-drop),
and [emails](#supplier-emails).

## What's inside

- **6 sources, one [shared CSV format](#shared-supplier-format)** → one canonical
  record (FX→GBP, rejects quarantined to S3 with reasons)
- **Real products**: the [Abt-Buy benchmark](#data); supplier costs
  are synthesized from retail (stated openly — open datasets don't carry supplier costs)
- **[Matching](#matching)**: each supplier product is matched by name to the shop's catalogue.
  Uncertain ones wait for a person
- **Scoring**: only matched products, at the shop's price. Landed cost (freight/duty/import VAT) + real-fee estimates +
  returns/storage allowances → margin, ROI, breakeven, capital @ MOQ →
  BUY / WATCH / SKIP / NO_DATA with the deciding rule stored
- **One score per supplier offer**: offers matched to the same shop product are compared in the
  dashboard, cheapest first. **SNS alerts** on new BUYs, **SQS DLQs** with redrive, EventBridge scheduling
- **[Dashboard](#dashboard)**: what came in, what happened to it and what is worth
  reselling, behind a demo login

Infra is Terraform applied via `tflocal`; Lambdas are dependency-free
(stdlib + boto3). LocalStack is pinned to 4.9, the last
fully-community line: 2026.x images require an auth token.

## Dashboard

`make dashboard` starts it at http://localhost:5173.

| Page | Shows |
|---|---|
| Overview | Every row flowing from its source to a decision, and the best buys |
| Products | A read-only grid with views, grouping, sorting, search and hidden columns. Arrow keys move between cells and Enter opens the costs behind a verdict |
| Review | Uncertain matches and hard-to-read prices, for a person to decide |
| Sources | Part of each supplier's original file beside the same product in the shared format, and which rows were rejected and why |
| Accuracy | How often matching and scan reading are right |

- **Counting**: a row that is sent again counts once. Rejected rows come from the newest
  run of each file, where file names that differ only by date and time are the same file.
- **Real or made up**: product names and shop prices are real. Costs, shipping,
  tax, fees and sales estimates are made up.
- **[Decisions](#review-decisions)** are used within seconds. Until then the page reads
  fresh results every two seconds.
- **Originals**: a scan or sample is found through a product or a source's newest file, never
  by a key from the browser, and only that source's own originals can be read.
- **Accuracy** reads `data/reports/accuracy.json`. A part that is missing shows "Not measured yet":

```json
{
  "matching": {
    "part": "practice", "products": 0,
    "automatic_matches_right": 0, "automatic_matches": 0,
    "matches_found": 0, "products_with_a_match": 0,
    "sent_to_a_person": 0
  },
  "scans": {
    "<reader>": {"fields": {"price": {"correct": 0, "total": 0}}, "seconds_per_page": 0}
  }
}
```

`part` is the folder of products that was measured: `practice` or `final_test`. Other
fields are ignored. If one part of the file is broken, the page says so and still shows
the other.

## Review decisions

A row asks one question at a time: is the price right, then is it the same product. The
answer has to fit the question. It can be changed while the row is waiting for review, and
after that it can only be undone.

| Answer | Effect |
|---|---|
| Same | Scored against the suggested shop product |
| Different | No match |
| A price, in GBP | Replaces the supplier's cost. Matching then carries on, so the row can come back with the second question |
| Not sure | Keeps waiting |

- **Sent again:** an answer is kept when the supplier sends the same list again. If the
  suggested shop product has changed since Same or Different, or the supplier's price has
  changed since a corrected price, the row is asked again.
- **Saved as:** one item per product in the `decisions` table, with `question` (`match` or
  `price`), `decision`, `price_gbp` for a price, `about` and `decided_at`. `about` is the
  suggested shop product's ID, or the supplier's price and currency. `previous` holds the
  answers it replaced, oldest first, and Undo restores the last one.
- **How it is used:** a stream on the table starts the profitability Lambda. An item it can't
  use fails, is tried twice more, then goes to the dead-letter queue. The result stays as it was.
- **Two events at once:** the Lambda reads the latest product and decision for every event. It
  stores a result only if no other event has stored one since, otherwise it starts again.

## Data

`make seed` downloads the Abt-Buy benchmark from Leipzig University's
[entity resolution datasets](https://dbs.uni-leipzig.de/research/projects/benchmark-datasets-for-entity-resolution):
1,081 Abt products, 1,092 Buy products and 1,097 known matches between them.
The dataset is downloaded, not included in this repo, and `data/` is gitignored.
Its page says the database group of Prof. Erhard Rahm makes it available under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); please credit that page
and the group's VLDB 2010 paper, "Evaluation of entity resolution approaches on
real-world match problems". The download is checked against a fixed SHA-256, and
later runs work offline from `data/raw/`.

The Abt products are shared between six made-up suppliers, one per source. Costs,
weights and order sizes are made up too, from a fixed seed, so every run writes the
same files. The dataset has no barcodes, so the offers have none.

| `source` | Supplier | Currency |
|---|---|---|
| `scrape` (website) | Northgate-Web | GBP |
| `email` (Excel attachment) | Harbour-Trading | GBP |
| `email_pdf` | Castle-Supplies | GBP |
| `email_scan` (scanned PDF) | Oldbridge-Stores | GBP |
| `api` | Bluewave-Global | USD |
| `file_drop` | Lindenhof-Handel | EUR |

30 products are sold by two to six
suppliers at different prices, and the Nikon SB600 flash is sold by all six.

| File under `data/` | Contents |
|---|---|
| `offers/<source>.csv` | One supplier's offers, in the shared format |
| `shop_catalogue.csv` | The shop's products, from Buy.csv: `shop_id`, `name`, `brand`, `description`, `price`, `currency`. Price and currency are blank when the dataset has no price |
| `practice/` | `offers.csv`, `shop_catalogue.csv` and `answers.csv` for 60% of products |
| `final_test/` | The same three files for the other 40% |
| `feeds/` | What the supplier API and Keepa mocks read. Keepa knows every shop product that has a price |

A product, its shop matches and all its offers are in one part only. `answers.csv`
has `supplier`, `item_number`, `product_id` (the same for every supplier's offer of
one product) and `shop_id`. An offer with several matches has several rows. `shop_id`
is blank for about 20% of products, whose shop match is left out of the catalogue
on purpose.

Build and tune matching with `data/practice/` only. `data/final_test/answers.csv` is
for the final score, and `data/raw/` contains every answer.

## Shared supplier format

Every source lands a UTF-8 CSV with these columns. `normalize.parse` reads it, and
rejects a bad row with a reason while the other rows go through.

| Column | Value |
|---|---|
| `supplier` | Supplier name |
| `source` | Source name, as in the table above |
| `item_number` | The supplier's own item number, unique within that supplier |
| `name` | Product name |
| `brand` | Brand, or blank if unknown |
| `price` | Unit price in `currency`, from 0.01 to 1,000,000, digits only |
| `currency` | A code listed in `config/fx_rates.yml` |
| `weight_kg` | Unit weight in kilograms |
| `order_size` | Smallest order, as a whole number of units |
| `original_file` | File, page or feed the row came from. Every source gives its S3 key |
| `original_row` | Position in that file, counting the first product as 1. For an Excel list, the row in the sheet |
| `needs_review` | `true` if a person should check a value, otherwise `false` |

Only `brand` may be blank. If a file has the same supplier and item number twice, the
first row is kept and the repeat is rejected with a reason. A product's ID is `supplier#item_number`, so two suppliers
can use the same item number. Results are stored under that ID. Demand, fees and
restrictions are looked up by shop product instead, so every offer for one shop product
gets the same ones.

## Website, API and file drop

Three suppliers send the same kind of list in different ways. `make run-sources` runs
them with the email supplier, or run one at a time:

| Command | What it reads | Problem added on purpose |
|---|---|---|
| `make run-source-scrape` | A local website on <http://localhost:8103>, 20 products to a page | One made-up product, `NGW-9999`, has no price and is rejected with "missing price" |
| `make run-source-api` | The supplier API, 100 products to a page | Page 2 fails with a 503 once in every run and is asked for again. The reply lists it under `retried` |
| `make run-source-file-drop` | `data/drop/lindenhof_offers.csv`, separated by semicolons, with prices like `1.234,50` | One made-up product, `LDH-9999`, is sent twice. It counts once and the repeat is rejected |

Each supplier's own file is kept in S3 as it arrived, under `originals/<source>/<date>/`.
Only `api/`, `email/`, `email_pdf/`, `email_scan/`, `file_drop/` and `scrape/` start the ingest Lambda, so storing an
original doesn't. The originals are uploaded first and the shared CSV last.

The API uses its own field names, such as `sku` and `unit_price`, and the poller renames them.
A product missing a field is rejected with a reason, except that the maker may be unknown.

The poller tries each page up to three times when the API is down, slow, rate limited or
returns a 5xx error. Any other refusal, such as a wrong key, fails straight away.

Each command stops with an error and uploads nothing if the website or API stays down, or
if the dropped file is missing, empty or in another format. A dropped file is refused
whole if any price, weight or order size uses a decimal point, because `1.234` could then
mean two different numbers. To try your own file, run
`.venv/bin/python sources/file_drop/read_drop.py <path>`.

## Supplier emails

`make run-source-email` sends five made-up emails to a local test inbox, leaving out any it
already has, then reads every email there that it hasn't handled yet. The inbox is
[Mailpit](https://mailpit.axllent.org), which `make up` starts: see the emails at
<http://localhost:8025>. It only listens on this computer and doesn't pass any email on.

| Email | What happens |
|---|---|
| "Excel price list" from Harbour Trading | An `.xlsx` with a title above the headings and prices as text, such as `£1,234.50`. Lands as source `email` |
| "PDF price list" from Castle Supplies | A PDF with one table over several pages and the headings repeated. Lands as source `email_pdf` |
| "Scanned price list" from Oldbridge Stores | A crooked, faint scan. Lands as source `email_scan`, read by the best [scan reader](#scanned-price-lists) on this computer |
| "Corrected price list" from Harbour Trading | The attachment is cut in half on purpose, so it is skipped |
| "Visit our stand" from a trade fair | Not from a supplier, so it is skipped |

- **What is kept:** each list that was read goes under `originals/<source>/<date>/`, like the
  other sources. Each whole email goes to `originals/emails/<id>.eml`, with a record beside it
  in `<id>.json` of the files read and what was skipped, with the reason. A skipped
  attachment is only kept inside its email.
- **Same email twice:** an email is recognised by its Message-ID. One with a record is never
  read again. Sending the demo again only makes new emails if the offers have changed.
- **No scan reader:** the scan is recorded as waiting in `<id>.waiting.json`, and the other
  emails carry on. Install a reader and run `make run-source-email` again to read it.
- **If it stops half-way:** nothing is uploaded if the inbox can't be read. If S3 fails,
  run it again. An email with no record is read and uploaded again, which updates the same
  products instead of adding more.
- **Rows:** a row with a missing or unreadable price still goes to ingest, which rejects it
  with a reason. A scanned row with an unreadable value does too. Runs of spaces in a PDF's
  product names become one space.
- **Newest wins:** if several new emails list the same item, the newest email's row is kept and
  the others are rejected as repeats.
- **Formats:** only known suppliers' addresses are read, from `SUPPLIERS` in
  `sources/email_ingest/parse_inbox.py`. A list needs the headings Item no., Description,
  Brand, Unit price, Weight kg and Minimum order, and a PDF table needs visible lines. A PDF
  with no text is read as a scan. One that mixes text and scanned pages is skipped.

Mailpit is pinned to v1.35.1, with its check for new versions turned off. It keeps emails
until its container is removed or restarted.

## Matching

`pipeline_shared/matching.py` finds a supplier's product in the shop's catalogue by
brand, model number and title. It uses fixed rules and the standard library only. The
profitability Lambda runs it on every product, then applies any
[decision](#review-decisions).

| Result | Verdict |
|---|---|
| `matched` | BUY, WATCH or SKIP at the shop's price, or NO_DATA when the shop has no price |
| `needs_review`, or a price to check | None, and no alert, until a person answers |
| `no_match` | None |

`make deploy` stores the catalogue in S3 as `catalogue/shop_catalogue.csv`. Each Lambda
container loads it once, and checks before every batch whether the stored file has changed,
so a new upload is used from the next batch. Products already scored keep their result until
their list arrives again or someone decides on them. If the file is missing or empty, the
batch is retried and then goes to the dead-letter queue, and no product is called unmatched.

To use the rules directly:

```python
catalogue = Catalogue(shop_rows)
catalogue.match("Acme Speedlight - XB600", "Acme")
```

The result has `outcome`, `match_reason` and `shop_product` (`id`, `name` and
`price_gbp`, which is null when the shop has no usable price).

| `outcome` | When |
|---|---|
| `matched` | The brand and full model number are the same, or neither has a model number and the brand and title words are the same |
| `needs_review` | Something is uncertain: similar model numbers, a different brand, or only a similar title. Also when the names differ on quantity, region, version, condition, accessory, colour or capacity. Colour and capacity count only when both names state one. `shop_product` is the best candidate |
| `no_match` | Nothing similar is in the catalogue. `shop_product` is null |

`make evaluate-matching` scores the rules on `data/practice/` and saves the result
under `matching` in `data/reports/accuracy.json`. Use `FOLDER=` for another folder
with the same three files. Each supplier's offer counts as one product.
The practice score shows how the rules do on products they were built with. It is not
the final test score.

## Layout

| Path | |
|---|---|
| `infra/` | Terraform: S3, DynamoDB (+streams/GSIs), Lambdas, EventBridge, SQS, SNS |
| `lambdas/` | api_poller, ingest, profitability |
| `shared/pipeline_shared/` | shared-format parser, FX, catalogue matching, profitability math (pure, tested) |
| `mocks/` | Keepa, Seller API, supplier API, supplier website (FastAPI, deterministic) |
| `sources/` | scraper, file drop, email and scan tooling |
| `seed/` | dataset download and preparation |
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

In the pipeline, `make run-source-email` prints which reader read each scan. The model is
used when it is installed and downloaded, then Tesseract. Page problems, such as a missing row,
are listed under `skipped` in the [email's record](#supplier-emails).

`read_scan(pdf_path)` in `sources/scan_reader/read_scan.py` returns the rows and the
problems, or raises `NoReaderError` when there is no reader.
