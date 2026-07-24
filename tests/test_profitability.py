import pytest

from pipeline_shared import profitability as pf

PRODUCT = {"unit_cost_gbp": 3.14, "weight_kg": 0.42, "moq": 500}
MARKET = {
    "price_gbp": 13.49,
    "avg_price_90d_gbp": 13.90,
    "sales_rank": 12480,
    "units_sold_30d": 340,
    "offer_count": 6,
}


def test_landed_cost_worked_example():
    # £3.14 + 0.42kg×£2.80 + 3.7% duty + 20% import VAT ≈ £5.38
    assert pf.landed_cost_gbp(3.14, 0.42) == pytest.approx(5.38, abs=0.01)


def test_score_watch_example():
    r = pf.score(PRODUCT, MARKET, None, restricted=False)
    assert r["verdict"] == "WATCH"
    assert r["profit_gbp"] == pytest.approx(2.60, abs=0.05)
    assert r["margin_pct"] == pytest.approx(0.193, abs=0.005)
    assert r["roi_pct"] == pytest.approx(0.483, abs=0.01)
    assert r["est_monthly_sales"] == 340
    assert r["capital_required_gbp"] == pytest.approx(500 * r["landed_cost_gbp"], abs=0.1)
    assert "margin" in r["verdict_reason"] or "ROI" in r["verdict_reason"]


def test_score_buy():
    market = dict(MARKET, price_gbp=19.99, avg_price_90d_gbp=19.50)
    r = pf.score(PRODUCT, market, None, restricted=False)
    assert r["verdict"] == "BUY"


def test_score_skip_unprofitable():
    market = dict(MARKET, price_gbp=6.99)
    r = pf.score(PRODUCT, market, None, restricted=False)
    assert r["verdict"] == "SKIP"
    assert "margin" in r["verdict_reason"]


def test_restricted_always_skips():
    market = dict(MARKET, price_gbp=19.99, avg_price_90d_gbp=19.50)
    r = pf.score(PRODUCT, market, None, restricted=True)
    assert r["verdict"] == "SKIP"
    assert "restricted" in r["verdict_reason"]


def test_no_data():
    r = pf.score(PRODUCT, None, None, restricted=False)
    assert r["verdict"] == "NO_DATA"
    assert "margin_pct" not in r


def test_spapi_fees_used_over_fallback():
    fees = {"total_fees_gbp": 4.75}
    r = pf.score(PRODUCT, MARKET, fees, restricted=False)
    assert r["total_fees_gbp"] == 4.75
    assert r["fees_source"] == "spapi"


def test_price_spike_blocks_buy():
    market = dict(MARKET, price_gbp=19.99, avg_price_90d_gbp=28.00)  # stability < 0.85
    r = pf.score(PRODUCT, market, None, restricted=False)
    assert r["verdict"] == "WATCH"
    assert "stability" in r["verdict_reason"]


def test_rank_curve_fallback_when_no_sold_data():
    market = dict(MARKET, units_sold_30d=None)
    r = pf.score(PRODUCT, market, None, restricted=False)
    assert r["est_monthly_sales"] == pf.rank_curve_sales(market["sales_rank"])


def test_breakeven_is_where_profit_zero():
    r = pf.score(PRODUCT, MARKET, None, restricted=False)
    be = r["breakeven_price_gbp"]
    r2 = pf.score(PRODUCT, dict(MARKET, price_gbp=be), None, restricted=False)
    assert r2["profit_gbp"] == pytest.approx(0, abs=0.02)
