# Profitability pipeline

This project answers one question: which suppliers' products are worth reselling?

Six made-up suppliers send their price lists in different ways, such as a website, an email with a
spreadsheet, or a scan of a printed page. The pipeline turns them all into one format, finds each product
in a shop's catalogue, works out the profit, and gives it a verdict: buy, watch or skip. When it isn't
sure that two products are the same, it asks a person.

It is built from AWS services and runs entirely on your own computer with
[LocalStack](https://www.localstack.cloud). You don't need an AWS account.

```mermaid
flowchart LR
    A["Suppliers' lists<br/>website, emails, API, file"] --> B["Clean up<br/>one shared format"]
    B --> C["Match<br/>find it in the shop"]
    C -->|sure| D["Score<br/>costs, fees, profit"]
    C -->|not sure| E["A person decides"]
    E --> D
    D --> F["Buy, watch or skip"]
    B -->|unreadable row| G["Rejected, with a reason"]
    C -->|nothing similar| H["No match"]
```

![The Overview page: 1,174 rows flow from six sources through cleaning and matching to a verdict](docs/images/overview.png)

*Every row that came in, and where it ended up.*

![The Review page: a supplier's product beside the shop's, with the differences marked, and the buttons Same, Different and Not sure](docs/images/review.png)

*An uncertain match, waiting for a person.*

Product names and shop prices in the pictures come from the
[Abt-Buy dataset](https://dbs.uni-leipzig.de/research/projects/benchmark-datasets-for-entity-resolution)
by the database group of Prof. Erhard Rahm, Leipzig University,
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Prices were converted to pounds. Costs are
made up.

## Run it

You need Docker, Python 3.12 or later, Node 20.19+ or 22.12+, Terraform, `make` and `zip`.

```bash
make setup
make demo
make dashboard
```

`make setup` runs once and needs the internet. It downloads roughly 1 GB. After that, everything works
offline. `make demo` takes two to three minutes and prints the totals when the demo is ready. Then
`make dashboard` opens it at <http://localhost:5173>. Log in with `demo` and `demo123`, and press Ctrl+C
to stop it.

| Command | What it does |
|---|---|
| `make reset-demo` | Puts the demo back to its starting point, in one to two minutes |
| `make stats` | Shows how many rows each source sent |
| `make test` | Runs the unit tests, which don't need Docker |
| `make down` | Stops everything and deletes the demo's data |

One supplier sends a scan, which needs a reader. On a Mac, `brew install tesseract` adds a simple one.
`make setup-vision` adds a more accurate model, about 700 MB, for Apple silicon Macs. With neither,
the other five lists still go through and the scan waits. The counts in the pictures are with the model.

Every command is in the [reference](docs/reference.md#running-it).

## What is real and what is made up

| Real | Made up |
|---|---|
| Product names, brands and shop prices, from the Abt-Buy dataset | The six suppliers, their costs, weights and order sizes |
| The known right answers used to measure matching | Amazon fees, sales estimates and selling limits |
| The emails, PDFs, web pages and API calls the pipeline reads, which are sent and read for real on your computer | Their contents, and a few mistakes added on purpose |
| The AWS code and Terraform | AWS itself: LocalStack stands in for it |

Shipping, duty and tax use simple fixed rates from `config/costs.yml`. The verdicts show how the
pipeline works. They aren't buying advice.

The dataset isn't in this repo. `make setup` downloads it and checks that it is the expected file.

## How accurate it is

In a final test on 463 products kept out of tuning, all 215 automatic matches were right. Those 215 are only
59% of the 365 products that had a match. It sent 146 of the 463 to a person, and wrongly said
"no match" for 36. When in doubt it asks, because a wrong match costs more than a question.

On 192 scanned products, the vision model read 93.3% of all fields exactly right and Tesseract 88.6%.

[The accuracy report](docs/accuracy.md) explains what was measured and what it doesn't show.

## How it was built

A person decides what to build, and a team of AI agents builds it. Each piece of work goes through the
same steps:

```mermaid
flowchart LR
    A["Plan"] --> B["A person approves"]
    B --> C["Developer agent<br/>builds and tests"]
    C --> D["Pull request"]
    D --> E["CI checks"]
    E --> F["Reviewer agent<br/>runs the app and tries to break it"]
    F -->|problem found| C
    F -->|passes| G["Merged"]
    G --> H["A person accepts"]
```

- The plan says what to build, what to leave out and how to check it. Nothing is built until a person
  approves it.
- The developer agent works on its own copy of the code and can't merge.
- The reviewer agent can't edit code. It merges only when its own checks and CI pass.
- After a second failed review, a third agent looks for the cause. After a third, the work stops and
  goes back to the person.
- CI runs the unit tests, lints the code, validates the Terraform and builds the dashboard for every
  push.

The agents' roles are in [`.claude/agents`](.claude/agents) and the rules they follow are in
[AGENTS.md](AGENTS.md). The planning tool is in [`folio/`](folio/README.md). The plans themselves stay
private.

## Known limits

- It has only run on LocalStack, never on AWS. Permissions are wide open and would need tightening first.
- It handles about 1,200 rows in the demo. Nothing larger has been tested.
- Matching was measured on one public dataset, not on real supplier lists.
- About 40% of matched products have no shop price in the dataset, so they can't be scored.
- Currency rates are fixed, and tax is simplified.
- The dashboard has one demo user and is meant for one computer.

## Read more

- [How it works](docs/report.html): the design, the profit calculation and the reasons behind them.
  GitHub shows this file as code, so open it from your own copy
- [Accuracy report](docs/accuracy.md)
- [Reference](docs/reference.md): commands, file formats, rules and where things are

## Credit

Products come from the Abt-Buy benchmark in Leipzig University's
[entity resolution datasets](https://dbs.uni-leipzig.de/research/projects/benchmark-datasets-for-entity-resolution),
made available by the database group of Prof. Erhard Rahm under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The group's paper is "Evaluation of entity
resolution approaches on real-world match problems", VLDB 2010.
