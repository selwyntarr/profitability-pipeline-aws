"""Profitability math — pure functions, no I/O, fully unit-tested.

Simple VAT model: import VAT is baked into landed cost, the sale price is
taken gross; no output-VAT/reclaim modeling (deterministic ballpark).
"""

from . import config


def landed_cost_gbp(unit_cost_gbp: float, weight_kg: float, cfg: dict | None = None) -> float:
    c = cfg or config.load("costs")
    base = unit_cost_gbp + weight_kg * c["shipping"]["sea_freight_gbp_per_kg"]
    duty = base * c["duty"]["default_rate"]
    vat = (base + duty) * c["vat"]["import_rate"]
    return round(base + duty + vat, 4)


def fallback_fees_gbp(price_gbp: float, weight_kg: float, cfg: dict | None = None) -> float:
    c = cfg or config.load("costs")
    referral = price_gbp * c["amazon_fees"]["referral_rate"]
    fba = c["amazon_fees"]["fba_bands_kg"][-1][1]
    for max_kg, fee in c["amazon_fees"]["fba_bands_kg"]:
        if weight_kg <= max_kg:
            fba = fee
            break
    return round(referral + fba, 4)


def rank_curve_sales(sales_rank: int, cfg: dict | None = None) -> int:
    c = (cfg or config.load("costs"))["demand"]
    est = c["rank_curve_a"] * max(sales_rank, 1) ** -c["rank_curve_b"]
    return int(min(est, c["max_monthly_sales"]))


def score(product: dict, market: dict | None, fees: dict | None,
          restricted: bool, cfg: dict | None = None) -> dict:
    """Score one product against its market snapshot.

    product: canonical record (unit_cost_gbp, weight_kg, moq, ...)
    market:  Keepa-shaped dict or None (-> NO_DATA)
    fees:    Seller-API fees estimate or None (-> fallback bands)
    """
    c = cfg or config.load("costs")
    landed = landed_cost_gbp(product["unit_cost_gbp"], product["weight_kg"], c)
    result = {
        "landed_cost_gbp": landed,
        "capital_required_gbp": round(landed * product.get("moq", 0), 2),
        "restricted": restricted,
    }
    if not market:
        result.update({"verdict": "NO_DATA", "verdict_reason": "there is no sales data for this product"})
        return result

    price = market["price_gbp"]
    total_fees = (
        fees["total_fees_gbp"] if fees
        else fallback_fees_gbp(price, product["weight_kg"], c)
    )
    allowances = round(
        price * c["allowances"]["returns_rate"]
        + c["allowances"]["storage_gbp_per_unit_month"], 4)
    profit = round(price - landed - total_fees - allowances, 4)
    margin = round(profit / price, 4)
    roi = round(profit / landed, 4)
    sold = market.get("units_sold_30d")
    est_sales = sold if sold is not None else rank_curve_sales(market["sales_rank"], c)
    offers = market.get("offer_count") or 1
    stability = round(price / market["avg_price_90d_gbp"], 4)
    # breakeven: price where profit = 0, accounting for price-proportional fees
    prop = c["amazon_fees"]["referral_rate"] + c["allowances"]["returns_rate"]
    fixed_fees = total_fees - price * c["amazon_fees"]["referral_rate"]
    breakeven = round(
        (landed + fixed_fees + c["allowances"]["storage_gbp_per_unit_month"]) / (1 - prop), 2)

    result.update({
        "amazon_price_gbp": price,
        "total_fees_gbp": round(total_fees, 4),
        "allowances_gbp": allowances,
        "profit_gbp": profit,
        "margin_pct": margin,
        "roi_pct": roi,
        "est_monthly_sales": est_sales,
        "est_monthly_profit_gbp": round(profit * est_sales / (offers + 1), 2),
        "breakeven_price_gbp": breakeven,
        "price_stability": stability,
        "fees_source": "spapi" if fees else "fallback_bands",
    })

    v = c["verdict"]
    if restricted:
        verdict, reason = "SKIP", "restricted/gated listing"
    elif (margin >= v["buy"]["min_margin"] and roi >= v["buy"]["min_roi"]
          and est_sales >= v["buy"]["min_monthly_sales"]
          and stability >= v["buy"]["min_price_stability"]):
        verdict, reason = "BUY", "all thresholds met"
    elif margin >= v["watch"]["min_margin"] and roi >= v["watch"]["min_roi"]:
        checks = []
        if margin < v["buy"]["min_margin"]:
            checks.append(f"margin {margin:.1%} < {v['buy']['min_margin']:.0%}")
        if roi < v["buy"]["min_roi"]:
            checks.append(f"ROI {roi:.1%} < {v['buy']['min_roi']:.0%}")
        if est_sales < v["buy"]["min_monthly_sales"]:
            checks.append(f"est sales {est_sales} < {v['buy']['min_monthly_sales']}")
        if stability < v["buy"]["min_price_stability"]:
            checks.append(f"price stability {stability:.2f} < {v['buy']['min_price_stability']}")
        verdict, reason = "WATCH", "; ".join(checks) or "marginal"
    else:
        if margin < v["watch"]["min_margin"]:
            reason = f"margin {margin:.1%} < {v['watch']['min_margin']:.0%}"
        else:
            reason = f"ROI {roi:.1%} < {v['watch']['min_roi']:.0%}"
        verdict = "SKIP"
    result.update({"verdict": verdict, "verdict_reason": reason})
    return result
