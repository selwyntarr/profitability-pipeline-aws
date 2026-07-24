from pipeline_shared import normalize

API_CSV = """sku,ean,name,brand,unit_cost_usd,weight_g,moq,category
GZF-000001,5012345678900,Widget A,BrandX,4.20,300,100,Kitchen
GZF-000002,,No EAN item,,2.10,150,50,
GZF-000003,5012345678901,Bad cost,,-1,100,50,
GZF-000004,5012345678902,x,,1.0,100,50,
"""

EMAIL_CSV = """Item No.,Description,EAN Code,FOB Price USD,Weight (KG),MOQ
SZH-000001,Utensil set,6941234567890,4.75,0.42,500
SZH-000002,Missing price,6941234567891,,,100
SZH-000003,Bad EAN,N/A,3.10,0.2,100
"""

SCRAPE_CSV = """sku,upc,title,price_gbp,availability,category,weight_kg,moq
a897fe39b1053632,a897fe39b1053632,A Light in the Attic,51.77,22,Poetry,0.4,20
b1053632a897fe39,b1053632a897fe39,Broken,,0,Fiction,0.3,20
"""


def test_parse_api():
    records, rejects = normalize.parse("api", API_CSV)
    assert len(records) == 2 and len(rejects) == 2
    rec = records[0]
    assert rec.product_id == "GZ-Foods#5012345678900"
    assert rec.unit_cost_gbp == round(4.20 * 0.79, 4)
    assert rec.weight_kg == 0.3
    # missing EAN falls back to SKU identity, still accepted
    assert records[1].ean is None
    reasons = {r.reason for r in rejects}
    assert any("cost" in r for r in reasons)


def test_parse_email():
    records, rejects = normalize.parse("email", EMAIL_CSV)
    assert len(records) == 1 and len(rejects) == 2
    assert records[0].supplier == "SZH-Trading"
    assert {r.reason for r in rejects} == {"missing FOB price", "invalid EAN: N/A"}


def test_parse_email_garbage_line():
    csv_text = EMAIL_CSV + "#### PRICE VALID UNTIL END OF MONTH ####\n"
    records, rejects = normalize.parse("email", csv_text)
    assert len(records) == 1 and len(rejects) == 3


def test_parse_scrape():
    records, rejects = normalize.parse("scrape", SCRAPE_CSV)
    assert len(records) == 1 and len(rejects) == 1
    rec = records[0]
    assert rec.currency_original == "GBP" and rec.unit_cost_gbp == 51.77
    assert rec.ean is None  # book UPCs are hex, not EAN digits
