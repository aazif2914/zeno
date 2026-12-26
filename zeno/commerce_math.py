"""Deterministic Ecommerce, Unit Economics & Management Math Engine.

Pure Python, zero LLM guessing, zero lag. Reuses active ``brand_profile``
currency when formatting outputs.
"""
from __future__ import annotations


def _currency() -> str:
    try:
        from .brand_profile import load_brand_profile

        return str(load_brand_profile().get("currency") or "USD").upper()
    except Exception:
        return "USD"


def _fmt_money(amount: float, cur: str | None = None) -> str:
    c = (cur or _currency()).upper()
    sym = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£"}.get(c, f"{c} ")
    return f"{sym}{amount:,.2f}"


def unit_economics(
    price: float,
    cogs: float,
    *,
    shipping: float = 0.0,
    fee_pct: float = 2.9,
    return_pct: float = 5.0,
    cpa: float = 0.0,
    currency: str | None = None,
) -> dict:
    """Compute product contribution margin, break-even ROAS, and scale verdict."""
    p = float(price)
    c = float(cogs)
    sh = float(shipping)
    if p <= 0:
        raise ValueError("Selling price must be greater than zero.")
    if c < 0 or sh < 0 or fee_pct < 0 or return_pct < 0 or cpa < 0:
        raise ValueError("Costs and percentages must be non-negative.")

    cur = (currency or _currency()).upper()
    payment_fee = p * (float(fee_pct) / 100.0)
    return_cost = p * (float(return_pct) / 100.0)
    gross_profit = p - c
    gross_margin_pct = (gross_profit / p) * 100.0
    markup_x = (p / c) if c > 0 else 0.0
    cm_before_ads = p - c - sh - payment_fee - return_cost
    cm_pct = (cm_before_ads / p) * 100.0
    be_roas = (p / cm_before_ads) if cm_before_ads > 0 else None
    profit_after_ads = cm_before_ads - float(cpa)

    if cm_before_ads <= 0:
        verdict = "KILL_OR_REPRICE"
        advice = "Negative unit margin before ads. Raise price or cut COGS/shipping immediately."
    elif be_roas is not None and be_roas <= 2.0 and (cpa == 0 or profit_after_ads > 0):
        verdict = "SCALE_READY"
        advice = "Strong margin headroom for paid traffic and bundles."
    elif cpa > 0 and profit_after_ads <= 0:
        verdict = "FIX_CPA"
        advice = f"Ads eat the margin. Keep CPA below {_fmt_money(cm_before_ads, cur)} to break even."
    else:
        verdict = "TEST_CAUTIOUSLY"
        advice = "Thin-to-moderate margin. Improve AOV with bundles before scaling spend."

    be_txt = f"{be_roas:.2f}x" if be_roas is not None else "Unprofitable"
    lines = [
        f"Unit Economics ({verdict})",
        f"- Price: {_fmt_money(p, cur)} · COGS: {_fmt_money(c, cur)} ({markup_x:.2f}x markup, {gross_margin_pct:.1f}% gross)",
        f"- Variable costs: shipping {_fmt_money(sh, cur)}, fees {_fmt_money(payment_fee, cur)}, returns {_fmt_money(return_cost, cur)}",
        f"- Contribution margin (pre-ads): {_fmt_money(cm_before_ads, cur)} ({cm_pct:.1f}%)",
        f"- Break-even ROAS: {be_txt} · Max CPA: {_fmt_money(max(0.0, cm_before_ads), cur)}",
    ]
    if cpa > 0:
        lines.append(f"- Profit after {_fmt_money(cpa, cur)} CPA: {_fmt_money(profit_after_ads, cur)}")
    lines.append(f"- Action: {advice}")
    return {
        "ok": True,
        "verdict": verdict,
        "price": round(p, 2),
        "gross_margin_pct": round(gross_margin_pct, 2),
        "markup_x": round(markup_x, 2),
        "contribution_margin": round(cm_before_ads, 2),
        "contribution_margin_pct": round(cm_pct, 2),
        "break_even_roas": round(be_roas, 2) if be_roas is not None else None,
        "max_cpa": round(max(0.0, cm_before_ads), 2),
        "profit_after_ads": round(profit_after_ads, 2),
        "text": "\n".join(lines),
    }


def discount_impact(margin_pct: float, discount_pct: float) -> dict:
    """Compute how much extra unit volume is needed to maintain the same profit."""
    m = float(margin_pct)
    d = float(discount_pct)
    if not (0 < m <= 100):
        raise ValueError("Margin % must be between 0 and 100.")
    if not (0 < d < 100):
        raise ValueError("Discount % must be between 0 and 100.")
    new_margin = m - d
    if new_margin <= 0:
        return {
            "ok": True,
            "viable": False,
            "required_volume_lift_pct": None,
            "text": f"A {d:g}% discount wipes out a {m:g}% margin completely (no volume can save it).",
        }
    multiplier = m / new_margin
    lift_pct = (multiplier - 1.0) * 100.0
    return {
        "ok": True,
        "viable": True,
        "new_margin_pct": round(new_margin, 2),
        "volume_multiplier": round(multiplier, 2),
        "required_volume_lift_pct": round(lift_pct, 1),
        "text": (
            f"Discount impact: cutting price {d:g}% at {m:g}% margin drops margin to {new_margin:g}%.\n"
            f"You need {lift_pct:.1f}% MORE unit sales ({multiplier:.2f}x volume) just to earn the same profit."
        ),
    }


def cash_conversion_cycle(dio: float, dso: float, dpo: float) -> dict:
    """Compute Cash Conversion Cycle = DIO + DSO - DPO."""
    ccc = float(dio) + float(dso) - float(dpo)
    if ccc <= 0:
        note = "Negative CCC — customers fund your inventory before you pay suppliers."
    elif ccc <= 30:
        note = "Healthy cash cycle."
    elif ccc <= 60:
        note = "Moderate cash tie-up; tighten receivables or negotiate supplier terms."
    else:
        note = "Heavy cash tie-up; cut slow stock or collect faster."
    return {
        "ok": True,
        "ccc_days": round(ccc, 1),
        "text": f"Cash Conversion Cycle: {ccc:.1f} days (DIO {dio:g} + DSO {dso:g} − DPO {dpo:g}). {note}",
    }


def safe_reorder_qty(daily_sales: float, lead_time_days: int, current_stock: float, safety_days: int = 7) -> dict:
    """Compute recommended PO quantity with safety stock buffer."""
    rate = float(daily_sales)
    lead = max(0, int(lead_time_days))
    safe = max(0, int(safety_days))
    stock = max(0.0, float(current_stock))
    if rate < 0:
        raise ValueError("Daily sales must be non-negative.")
    needed = rate * (lead + safe)
    order_qty = max(0.0, needed - stock)
    return {
        "ok": True,
        "reorder_qty": round(order_qty, 1),
        "target_stock": round(needed, 1),
        "text": (
            f"Reorder recommendation: {order_qty:,.0f} units "
            f"(target {needed:,.0f} for {lead}d lead + {safe}d safety − {stock:,.0f} on hand)."
        ),
    }


def abc_inventory(items: list[dict]) -> dict:
    """Classify SKUs into A (top 80% rev), B (next 15%), C (bottom 5%)."""
    clean = []
    for it in items or []:
        sku = str(it.get("sku") or it.get("name") or "SKU").strip()
        rev = max(0.0, float(it.get("revenue") or 0))
        clean.append({"sku": sku, "revenue": rev})
    clean.sort(key=lambda x: x["revenue"], reverse=True)
    total = sum(x["revenue"] for x in clean)
    if total <= 0:
        return {"ok": False, "detail": "Provide positive revenue values.", "text": "No positive SKU revenue found."}

    cum = 0.0
    buckets: dict[str, list[dict]] = {"A": [], "B": [], "C": []}
    ranked = []
    for x in clean:
        share = (x["revenue"] / total) * 100.0
        pct_before = (cum / total) * 100.0
        cum += x["revenue"]
        tier = "A" if pct_before < 80.0 else ("B" if pct_before < 95.0 else "C")
        row = {**x, "share_pct": round(share, 1), "tier": tier}
        buckets[tier].append(row)
        ranked.append(row)
    lines = [
        f"ABC Inventory Matrix ({len(ranked)} SKU(s)):",
        f"- A (protect stock, top ~80%): {', '.join(r['sku'] for r in buckets['A']) or 'none'}",
        f"- B (monitor weekly, ~15%): {', '.join(r['sku'] for r in buckets['B']) or 'none'}",
        f"- C (liquidate/bundle, bottom ~5%): {', '.join(r['sku'] for r in buckets['C']) or 'none'}",
    ]
    return {"ok": True, "ranked": ranked, "buckets": buckets, "text": "\n".join(lines)}


def ad_efficiency(revenue: float, ad_spend: float, *, ltv: float = 0.0, cac: float = 0.0) -> dict:
    """Compute MER and optional LTV:CAC ratio."""
    rev = float(revenue)
    spend = float(ad_spend)
    if spend <= 0:
        raise ValueError("Ad spend must be greater than zero.")
    mer = rev / spend
    ltv_cac = (float(ltv) / float(cac)) if (ltv > 0 and cac > 0) else None
    lines = [f"Ad Efficiency: MER = {mer:.2f}x ({_fmt_money(rev)} revenue ÷ {_fmt_money(spend)} spend)"]
    if ltv_cac is not None:
        health = "healthy (>=3x)" if ltv_cac >= 3.0 else "weak (<3x — fix retention or CAC)"
        lines.append(f"- LTV:CAC = {ltv_cac:.2f}x — {health}")
    return {
        "ok": True,
        "mer": round(mer, 2),
        "ltv_cac": round(ltv_cac, 2) if ltv_cac is not None else None,
        "text": "\n".join(lines),
    }


def founder_scorecard(
    *,
    cash_collected: float,
    revenue: float,
    ad_spend: float,
    margin_pct: float,
    overdue_count: int = 0,
    low_stock_a_skus: int = 0,
) -> dict:
    """Build a crisp 5-number weekly founder scorecard."""
    cur = _currency()
    mer = (float(revenue) / float(ad_spend)) if float(ad_spend) > 0 else None
    flags: list[str] = []
    if margin_pct < 25:
        flags.append("Contribution margin under 25% — audit pricing/COGS.")
    if mer is not None and mer < 2.5:
        flags.append("MER under 2.5x — tighten ad spend or creative hooks.")
    if overdue_count > 0:
        flags.append(f"{overdue_count} overdue invoice(s) — run `payment`.")
    if low_stock_a_skus > 0:
        flags.append(f"{low_stock_a_skus} A-tier SKU(s) low on stock — draft PO.")
    lines = [
        "Weekly Founder Scorecard",
        f"- Cash collected: {_fmt_money(float(cash_collected), cur)}",
        f"- Revenue: {_fmt_money(float(revenue), cur)} · Contribution margin: {float(margin_pct):.1f}%",
        f"- MER: {f'{mer:.2f}x' if mer is not None else 'N/A'}",
        f"- Overdue invoices: {int(overdue_count)} · Low-stock A-SKUs: {int(low_stock_a_skus)}",
    ]
    if flags:
        lines.append("Priority flags:\n" + "\n".join(f"  ! {f}" for f in flags))
    else:
        lines.append("Status: All core metrics inside healthy bounds.")
    return {"ok": True, "mer": round(mer, 2) if mer is not None else None, "flags": flags, "text": "\n".join(lines)}
