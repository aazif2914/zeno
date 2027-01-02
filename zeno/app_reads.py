"""Bounded reads for local interactive turns. No model, mutation or raw provider errors."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation

from . import broker, discord_bot, ecommerce, google_workspace, meta_api, phone, smarthome, spotify
from .private_text import mask_secrets


class Unavailable(Exception):
    """Only fixed messages written here are suitable for the user."""


@dataclass(frozen=True)
class View:
    summary: str
    rows: tuple[str, ...] = ()
    count: int = 1
    references: tuple = ()


def clean(value, length=130):
    return mask_secrets(" ".join(str(value).split()))[:length]


def listing(label, rows, more=False):
    rows = tuple(rows)
    n = len(rows)
    summary = f"{label}. Showing {n}." if n else f"{label}. No matching items."
    if more:
        summary += " There are more."
    return View(summary, rows, n)


def require(ok, message):
    if not ok:
        raise Unavailable(message)


def instagram(op, arg):
    require(meta_api.configured(), "Connect your professional Instagram account in Apps.")
    if op=="threads":
        from .meta_dm import list_conversations
        data=list_conversations()
        require(data["ok"],data.get("detail","Check messaging permissions in Apps."))
        view=listing("Instagram conversations",
                       [clean(", ".join(row["participants"]) or "Unknown") + " · " + clean(row["updated_time"] or "Date unavailable")
                        for row in data["conversations"]], data.get("more",False))
        return View(view.summary,view.rows,view.count,tuple((data["account"],row["id"]) for row in data["conversations"]))
    if op=="comments":
        try:
            media = meta_api._get(f"/{meta_api._ig_user_id()}/media", {"fields":"id", "limit":"1"})["data"]
            if media==[]:
                return listing("No recent post to check",[])
            key = str(media[0]["id"])
            if not key.isdecimal():
                raise ValueError()
            response=meta_api._get(f"/{key}/comments",{"fields":"username,text,timestamp","limit":"10"})
            comments=response["data"]
            if not isinstance(comments,list):
                raise ValueError()
            return listing("Comments on the latest Instagram post",
                           [clean(row["timestamp"])[:10]+" · "+clean(row.get("username") or "Author unavailable")
                            +" · "+clean(row["text"]) for row in comments[:10]],
                           bool(response.get("paging",{}).get("next")))
        except Exception:
            raise Unavailable("I couldn't read comments. Check comment access for this post in Meta.") from None
    if op == "engagement":
        rows = meta_api.engagement()
        require(all(row.get("id") for row in rows), "Instagram didn't identify these posts.")
        items = []
        for post in rows:
            counts = []
            for field, label in (("like_count", "likes"), ("comments_count", "comments")):
                count = post.get(field)
                counts.append(f"{count} {label}" if type(count) is int else label + " unavailable")
            items.append(clean(post.get("timestamp", ""))[:10] + " · " + " · ".join(counts))
        return listing("Engagement on up to five recent Instagram posts", items)
    if op == "profile":
        profile = meta_api.get_profile()
        require(
            profile.get("username"), "Instagram didn't return a profile. Check account access in Apps."
        )
        counts = []
        for key, label in (("followers", "followers"), ("media_count", "posts")):
            number = profile.get(key)
            counts.append(f"{number} {label}" if type(number) is int else f"{label} unavailable")
        return View(
            "Instagram reports " + " and ".join(counts) + ".", ("@" + clean(profile["username"]),)
        )
    items = meta_api.list_media(limit=5)
    return listing(
        "Latest Instagram posts, up to five",
        (
            f"{clean(item['timestamp'])[:10]} · {clean(item['media_type'])} · {clean(item['caption']) or '(No caption)'}"
            for item in items
            if item["id"]
        ),
    )


def store(op, arg):
    if op == "customers":
        from .app_watch import customer_view
        return customer_view()
    require(ecommerce.store_connection()["configured"], "Connect WooCommerce in Apps first.")
    if op == "fulfillment":
        from .app_watch import fulfillment
        return fulfillment()
    if op == "processing":
        orders = ecommerce.woo_request("orders?status=processing&per_page=10")
        require(
            isinstance(orders, list) and all(row.get("status") == "processing" for row in orders),
            "I couldn't verify which orders are processing.",
        )
        totals = {}
        unknown = 0
        rows = []
        for item in orders[:10]:
            code = item.get("currency")
            try:
                amount = Decimal(str(item.get("total")))
            except InvalidOperation:
                amount = None
            if (
                not isinstance(code, str)
                or not code.isalpha()
                or amount is None
                or not amount.is_finite()
            ):
                unknown += 1
                value = "amount or currency unavailable"
            else:
                totals[code] = totals.get(code, Decimal(0)) + amount
                value = f"{code} {amount}"
            rows.append(f"#{clean(item['id'])} · {value}")
        label = f"{len(rows)} processing orders in the latest ten results"
        if unknown:
            label += f". {unknown} missing amounts or currencies, excluded from totals"
        if totals:
            rows.append(
                "Known order totals · "
                + " / ".join(f"{code} {total}" for code, total in sorted(totals.items()))
            )
        return View(label + ".", tuple(rows), len(orders[:10]))
    if op == "overview":
        info = ecommerce.store_status()
        orders, stock = info["open_orders"], info["out_of_stock"]
        return View(
            f"Store sample. {orders} processing orders in up to ten results and "
            f"{stock} out-of-stock products in up to twenty.",
            count=orders + stock,
        )
    products = op == "stock"
    path = (
        "products?stock_status=outofstock&per_page=10"
        if products
        else "orders/" + arg if arg else "orders?per_page=10"
    )
    data = ecommerce.woo_request(path)
    if arg:
        require(
            isinstance(data, dict) and str(data.get("id")) == arg,
            "I couldn't verify that order number. Check the order ID and store access.",
        )
        data = [data]
    require(isinstance(data, list), "WooCommerce didn't return a list. Test access in Apps.")
    if products:
        return listing("Out-of-stock products, up to ten", (clean(item["name"]) for item in data[:10]))
    label = "Recent store orders, up to ten"
    if arg:
        status = data[0]["status"]
        label = "Order status"
        if status in (
            "pending",
            "processing",
            "on-hold",
            "completed",
            "cancelled",
            "refunded",
            "failed",
        ):
            label = "The order is " + status
    return listing(
        label,
        (
            f"#{clean(row['id'])} · {clean(row['status'])} · {clean(row.get('currency', ''))} "
            f"{clean(row.get('total', 'total unavailable'))}"
            for row in data[:10]
        ),
    )


def music(op, arg):
    if op == "devices":
        require(
            spotify.spotify_status()["playback_ready"],
            "Add a Spotify user access token in Apps for device access.",
        )
        result = spotify.player_devices()
        require(result.get("ok"), "Spotify couldn't list players. Check user permissions and reconnect.")
        devices = result["devices"]
        return listing(
            "Spotify players",
            (
                clean(item["name"]) + (" · active" if item.get("is_active") else "")
                for item in devices[:10]
            ),
            len(devices) > 10,
        )
    require(spotify.spotify_status()["configured"], "Connect Spotify in Apps for catalog search.")
    result = spotify.search_tracks(arg, limit=5)
    require(result.get("ok"), "Spotify search failed. Test catalog access in Apps.")
    return listing(
        "Spotify matches, up to five",
        (clean(item["name"]) + " — " + clean(item["artist"]) for item in result["tracks"][:5]),
    )


def home(op, arg):
    result = smarthome.list_entities()
    require(result.get("ok"), "I couldn't read Home Assistant. Check the address and token in Apps.")
    entities = result["entities"]
    if op == "lights":
        entities = [e for e in entities if e["entity_id"].startswith("light.")]
    label = "Home Assistant devices, up to 50 checked"
    if op == "lights":
        n = sum(e["state"] == "on" for e in entities)
        label = f"{n} of {len(entities)} lights in this view report being on"
    return listing(
        label, (f"{clean(e['name'])} · {clean(e['state'])}" for e in entities[:12]), len(entities) > 12
    )


def tuya(op, arg):
    from .service_setup import _tuya_entries

    entries = _tuya_entries()
    require(entries, "Configure a Tuya device ID, LAN address and local key first. See Apps.")
    try:
        import tinytuya
    except ImportError:
        raise Unavailable("Install the optional tinytuya package for LAN checks.") from None
    rows = []
    for entry in entries[:5]:
        device = tinytuya.Device(str(entry["id"]), entry["ip"], entry["key"])
        device.set_socketTimeout(3)
        data = device.status()
        require(
            isinstance(data, dict) and isinstance(data.get("dps"), dict),
            "I couldn't verify all selected Tuya devices. Check power, address and local key.",
        )
        # Datapoint semantics vary by model. Never infer power from the first field.
        rows.append(
            clean(entry.get("name") or "Device") + f" · reachable, {len(data['dps'])} data points"
        )
    return listing("Tuya LAN devices", rows, len(entries) > 5)


def android(op, arg):
    from .service_setup import android_check

    check = android_check()
    if check["state"] != "Connected":
        raise Unavailable("Android USB. " + check["detail"])
    require(len(check["devices"]) == 1, "Connect just one Android device for this check.")
    info = phone.device_info()
    require(
        info.get("ok") and info.get("model") and info.get("android"),
        "Android didn't return device information. Unlock the phone and check USB authorization.",
    )
    return View(
        "One authorized Android device responded.",
        (f"{clean(info['model'])} · Android {clean(info['android'])}",),
    )


def discord(op, arg):
    state = discord_bot.discord_status()
    require(state["configured"], "Add your bot token in Apps under Discord.")
    if op == "servers":
        servers = discord_bot.servers()
        return listing(
            "Discord servers visible to the bot, up to ten",
            (clean(item["name"]) for item in servers[:10]),
        )
    require(
        discord_bot.test_discord_connection().get("ok"),
        "Discord couldn't verify the bot token. Test it in Apps.",
    )
    runtime = (
        clean(state.get("runtime", "unknown"))
        if state["installed"]
        else "unavailable without discord.py"
    )
    return View(f"Discord accepted the token. The bot is {runtime}.")


def paper(op, arg):
    state = broker.broker_status()
    require(not state.get("blocked"), "Live brokerage is disabled. Use a paper account.")
    require(state["configured"], "Connect an Alpaca paper account in Apps.")
    data = broker.read_paper(op)
    if op == "positions":
        return listing(
            "Paper positions",
            (f"{clean(p['symbol'])} · {clean(p['qty'])} units" for p in data[:10]),
            len(data) > 10,
        )
    return View(
        "I checked your paper account. Balances are private.",
        (
            f"Equity {clean(data['equity'])} · Cash {clean(data['cash'])} {clean(data.get('currency',''))}",
        ),
    )


def workspace(op, arg):
    require(
        google_workspace.status()["configured"],
        "Connect Google Workspace in Apps with the required read permissions.",
    )
    try:
        result = google_workspace.list_items("calendar" if op=="meeting" else op)
    except ValueError:
        raise Unavailable(
            f"Google couldn't verify {op} access. Check the token and this service's read permission."
        ) from None
    if op == "meeting":
        from datetime import timedelta
        now = datetime.now().astimezone()
        events = [(datetime.fromisoformat(row["detail"]).astimezone(), row) for row in result["items"]
                  if "T" in row["detail"]]
        upcoming = sorted((t,i) for i,(t,row) in enumerate(events) if t>=now)
        if not upcoming:
            return listing("No upcoming timed meeting in the first ten calendar results",[])
        start,index=upcoming[0]
        prep=max(now,start-timedelta(minutes=10))
        rows=[clean(events[index][1]["title"]),f"Prepare {prep:%a %d %b %H:%M} · starts {start:%H:%M %Z}"]
        return View("Next meeting " + start.strftime("%A at %H:%M") + ". " +
                    ("Prepare now." if prep==now else "Prepare at "+prep.strftime("%H:%M")+"."),tuple(rows))
    rows = []
    for item in result["items"]:
        detail = clean(item["detail"])
        if op == "calendar" and "T" in detail:
            detail = datetime.fromisoformat(detail).astimezone().strftime("%a %d %b %H:%M %Z")
        rows.append(clean(item["title"]) + (" · " + detail if detail else ""))
    label = {
        "calendar": "Upcoming calendar events",
        "drive": "Recently modified Drive files",
        "tasks": "Open Google tasks",
    }[op]
    if op == "calendar" and rows:
        first = result["items"][0]["detail"]
        if first:
            date = datetime.fromisoformat(first)
            when = (
                date.astimezone().strftime("%A at %H:%M") if "T" in first else date.strftime("%A, %d %B")
            )
            label = "First event in the calendar view, " + when
    return listing(label, rows, result["more"])
