"""A bounded, read-only order report for a calendar day on the owner's PC."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import re
from urllib.parse import urlencode

from . import ecommerce
from .app_reads import clean
from .mail_conversation import result


def match(line):
    hit = re.fullmatch(
        r"(?:(?:show|check|summarize|review|give)(?: me)? (?:my |our |the )?(?:woocommerce |store |shop )?"
        r"(?:(today|yesterday)(?:'s|s)? sales|sales (?:for )?(today|yesterday))"
        r"|(?:what|how much) (?:did|have) (?:i|we) (?:sell|sold)(?: on woocommerce)? (today|yesterday)"
        r"|(?:what (?:are|were)|how (?:are|were)) (?:my |our )?sales (today|yesterday))",
        line.casefold().replace("’","'"))
    return next((v for v in hit.groups() if v),None) if hit else None


def _utc(raw):
    instant = datetime.fromisoformat(raw)
    return instant.replace(tzinfo=timezone.utc) if instant.tzinfo is None else instant.astimezone(timezone.utc)


def report(day):
    def reply(message, status, **opts):
        return result(message,status,operation="woocommerce.sales_day",**opts)
    if not ecommerce.store_connection()["configured"]:
        return reply("Connect WooCommerce in Apps to check order totals.","clarify")
    # Convert each boundary separately so a local daylight-saving change is respected.
    start = datetime.combine(day,time.min).astimezone(timezone.utc)
    end = datetime.combine(day+timedelta(days=1),time.min).astimezone(timezone.utc)
    params = dict(after=(start-timedelta(seconds=1)).isoformat(),before=end.isoformat(),
                  dates_are_gmt="true",per_page=100,orderby="id",order="asc",
                  _fields="id,date_created_gmt,date_paid_gmt,status,currency,total,line_items,refunds")
    totals, products = Counter(), Counter()
    seen = set()
    paid = other = refunded = 0
    reason = ""
    for page in range(1,6):
        try:
            rows = ecommerce.woo_request("orders?"+urlencode(dict(params,page=page)))
            if not isinstance(rows,list) or len(rows)>100:
                raise ValueError
            for row in rows:
                oid = row["id"]
                if type(oid) is not int or oid<=0 or oid in seen:
                    raise ValueError
                if not start <= _utc(row["date_created_gmt"]) < end:
                    raise ValueError
                seen.add(oid)
                if row["status"] in ("pending","on-hold","cancelled","failed","checkout-draft","refunded"):
                    other+=1
                    continue
                if row["status"] not in ("completed","processing") or not row.get("date_paid_gmt"):
                    raise ValueError
                _utc(row["date_paid_gmt"])
                code = row["currency"]
                amount = str(row["total"])
                if not re.fullmatch("[A-Z]{3}",code) or not re.fullmatch(r"\d{1,15}(?:\.\d{1,8})?",amount):
                    raise ValueError
                items = row["line_items"]
                if not isinstance(items,list) or not isinstance(row["refunds"],list):
                    raise ValueError
                quantities = Counter()
                for item in items:
                    if (type(item["quantity"]) is not int or item["quantity"]<=0
                            or not isinstance(item["name"],str) or not item["name"].strip()):
                        raise ValueError
                    quantities[clean(item["name"],75)] += item["quantity"]
                products.update(quantities)
                totals[code]+=Decimal(amount)
                paid+=1
                refunded+=bool(row["refunds"])
            if len(rows)<100:
                break
        except Exception:
            if not paid:
                return reply("I couldn't verify that day's orders. Check WooCommerce access and order details.","failed")
            reason = "Some orders could not be verified. These totals are incomplete."
            break
    else:
        reason = "Stopped at 500 orders. More orders may exist."
    amounts = " / ".join(f"{currency} {total:f}" for currency,total in sorted(totals.items()))
    summary = f"{day.isoformat()} · {paid} paid orders created that day, local time."
    if amounts:
        summary += " Gross order totals before refunds · "+amounts+"."
    if reason:
        summary = reason+" "+summary
    lines=[summary, f"Excluded {other} other orders. {refunded} included orders have refunds."]
    lines.extend(f"{quantity} × {name}" for name,quantity in products.most_common(10))
    if len(products)>10:
        lines.append("Showing the ten highest quantities.")
    return reply("\n".join(lines),"partial" if reason else "done",spoken=summary,count=paid)


def for_period(period):
    if period not in ("today","yesterday"):
        raise ValueError("Choose today or yesterday.")
    return report(date.today()-timedelta(days=period=="yesterday"))


def unpaid():
    op="woocommerce.unpaid"
    if not ecommerce.store_connection()["configured"]:
        return result("Connect WooCommerce in Apps first.","clarify",operation=op)
    rows=ecommerce.woo_request("orders?status=pending&per_page=11&_fields=id,status")
    if not isinstance(rows,list) or not all(row["status"]=="pending" and type(row["id"]) is int for row in rows):
        raise ValueError("Unexpected order data.")
    count=min(10,len(rows))
    summary=f"Orders awaiting payment · showing {count}." + (" There are more." if len(rows)>count else "")
    return result("\n".join([summary,*[f"#{r['id']}" for r in rows[:10]]]),operation=op,count=count,spoken=summary)
