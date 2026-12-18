# How accurate is it?

Two parts of the pipeline can get something wrong: deciding that two product names mean the same
product, and reading a scanned price list. Both were measured against known answers.

## Matching products

A supplier and a shop often write the same product's name differently. Matching decides which shop
product, if any, a supplier's product is.

We split the dataset before writing the rules. The practice products were used to build and tune them.
The final products were kept out of tuning, and the final test ran once. This is its first and only
score.

| | Final test | Practice |
|---|---|---|
| Products | 463 | 708 |
| Automatic matches that were right | 215 of 215 | 360 of 360 |
| Products with a match that were matched automatically | 215 of 365 (58.9%) | 360 of 560 (64.3%) |
| Sent to a person | 146 of 463 (31.5%) | 232 of 708 (32.8%) |
| Products whose match we removed on purpose | 98 | 148 |
| ...and that were then wrongly matched to something else | 0 | 0 |

All 215 automatic matches were right, but the rules only matched 59% of the products that had a match by
themselves. That is the trade we chose. When in doubt the pipeline asks a person, because a wrong match
costs more than a question: it would compare the price with the wrong product.

- We removed the shop's copy of 98 products on purpose, to see if the rules would match them to something
  else. They never did.
- Of the 146 products sent to a person, 102 already had the right product suggested.
- 36 of the 365 products with a match were wrongly given "no match". Nobody is asked about those, so
  they are missed.

With 463 products, some of this is luck. The 95% interval is 98.2% to 100% for automatic matches being
right, and 53.8% to 63.8% for products with a match being matched automatically.

### Limits

- The practice and final products come from the same public dataset, the
  [Abt-Buy benchmark](reference.md#data). The test shows how matching does on new products of the same
  kind. It doesn't show how it would do on real supplier lists.
- While the pipeline was being joined together, a developer and a reviewer saw overall totals and some
  matched pairs that could include final products. The matching rules didn't change after that.

## Reading scans

One supplier sends crooked, faint scans. Two readers read the same 8 pages, with 192 products in total.
Both run on this computer.

| Read exactly right | Tesseract (plain text recognition) | PaddleOCR-VL (small vision model) |
|---|---|---|
| Item number | 192 of 192 (100%) | 192 of 192 (100%) |
| Description | 91 of 192 (47.4%) | 141 of 192 (73.4%) |
| Unit price | 179 of 192 (93.2%) | 183 of 192 (95.3%) |
| Pack size | 188 of 192 (97.9%) | 186 of 192 (96.9%) |
| Pack price | 183 of 192 (95.3%) | 186 of 192 (96.9%) |
| Weight | 188 of 192 (97.9%) | 187 of 192 (97.4%) |
| All fields | 1,021 of 1,152 (88.6%) | 1,075 of 1,152 (93.3%) |
| Seconds per page | 0.63 | 4.53 |

The vision model got more right, mostly in descriptions, and took about seven times as long. The
pipeline uses it when it is installed, and Tesseract when it isn't.

Descriptions score low because one wrong character counts as wrong, and some of the mistakes are only
spaces. Ignoring spaces, Tesseract got 113 of 192 and the vision model 167. We added that count after
seeing the first results, so it isn't in the totals.

Each page has one unit price smudged on purpose, 8 in all. The pipeline checks every row by multiplying the
unit price by the pack size and comparing it with the printed pack price. A row that doesn't add up goes
to a person, or is rejected if it has no usable price.

### Limits

- We made these scans ourselves, all in one layout. Real scans vary more.
- Nothing catches a misread description, and a misread weight is only caught if it is outside 0.010 to
  100 kg.
- The times are from one Apple silicon Mac, and leave out loading the model.

## Where the figures are

The figures are in [accuracy.json](accuracy.json), and the dashboard's Accuracy page reads them from
there. `make evaluate-matching` scores the practice products and `make compare-scans` scores the scan
readers. Both save to `data/reports/accuracy.json`, which the page only shows
[if you ask it to](reference.md#dashboard).
