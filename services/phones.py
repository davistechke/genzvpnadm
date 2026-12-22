"""Phone statistics for the admin panel: how many different phones connected today / this week / ever, and what kind of
phones they are (model and Android version)."""
import re
from datetime import datetime, time as dtime, timedelta

from flask import current_app
from sqlalchemy import BigInteger, Text, cast, func, update

from models import PhoneInfo, PhoneSeen, Presence, Setting, UsageDay, db, get_setting, set_setting, utcnow


def stats():
    """A phone counts for today / this week if it connected at least once since then; `total` is every phone ever."""
    off = timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])
    today = (utcnow() + off).date()
    start = lambda d: datetime.combine(d, dtime.min) - off
    count = lambda since: db.session.query(func.count(PhoneSeen.device)).filter(PhoneSeen.last_connected >= since).scalar() or 0
    return {"today": count(start(today)), "week": count(start(today - timedelta(days=today.weekday()))),
            "total": db.session.query(func.count(PhoneSeen.device)).scalar() or 0}


# ---------------------------------------------------------------- phone model and Android version
SDK_TO_ANDROID = {21: "5.0", 22: "5.1", 23: "6", 24: "7.0", 25: "7.1", 26: "8.0", 27: "8.1", 28: "9", 29: "10", 30: "11",
                  31: "12", 32: "12L", 33: "13", 34: "14", 35: "15", 36: "16"}

# Android's own HTTP client says who it is: "Dalvik/2.1.0 (Linux; U; Android 13; SM-A135F Build/TP1A.220624.014)".
# Used only when the app did not send the details itself (older app versions).
_UA = re.compile(r"Android\s+([0-9][0-9.]*);\s*([^;)]*?)\s*(?:Build/|[;)])", re.I)


def _text(value, limit):
    return re.sub(r"[^\w .+\-/()]", "", str(value or "")).strip()[:limit]


def clean_info(data, user_agent=""):
    """Phone details from a presence report, made safe to store. Returns only the fields that were actually found, so a
    later report without details never wipes what is already known."""
    out = {"manufacturer": _text(data.get("manufacturer"), 40), "model": _text(data.get("model"), 60),
           "android": re.sub(r"[^0-9A-Za-z.]", "", str(data.get("android") or ""))[:12]}
    try:
        sdk = int(data.get("sdk"))
    except (TypeError, ValueError):
        sdk = 0
    out["sdk"] = sdk if 1 <= sdk <= 99 else 0
    m = _UA.search(user_agent or "")
    if m:
        ua_model = _text(m.group(2), 60)
        if not out["android"]:
            out["android"] = m.group(1)[:12]
        if not out["model"] and ua_model and ua_model.upper() != "K":   # "K" is what browsers send when hiding the model
            out["model"] = ua_model
    if not out["android"] and out["sdk"] in SDK_TO_ANDROID:
        out["android"] = SDK_TO_ANDROID[out["sdk"]]
    return {k: v for k, v in out.items() if v}


def phone_name(manufacturer, model):
    """'Samsung SM-A135F'. The maker is left out when the model already starts with it."""
    manufacturer, model = (manufacturer or "").strip(), (model or "").strip()
    if not model:
        return manufacturer.title() if manufacturer else ""
    if manufacturer and not model.lower().startswith(manufacturer.lower()):
        return f"{manufacturer.title() if manufacturer.islower() or manufacturer.isupper() else manufacturer} {model}"
    return model


def android_label(android, sdk=0):
    android = (android or "").strip() or SDK_TO_ANDROID.get(sdk or 0, "")
    return f"Android {android}" if android else ""


def _version_key(label):
    nums = re.findall(r"\d+", label)
    return tuple(int(n) for n in nums) or (0,)


def breakdown():
    """Which phones and Android versions the phones that ever connected use (from PhoneInfo)."""
    rows = db.session.query(PhoneInfo.manufacturer, PhoneInfo.model, PhoneInfo.android, PhoneInfo.sdk).all()
    models, versions = {}, {}
    for maker, model, android, sdk in rows:
        name, ver = phone_name(maker, model), android_label(android, sdk)
        if name:
            models[name] = models.get(name, 0) + 1
        if ver:
            versions[ver] = versions.get(ver, 0) + 1
    total = db.session.query(func.count(PhoneSeen.device)).scalar() or 0
    return {"models": sorted(models.items(), key=lambda kv: (-kv[1], kv[0])),
            "versions": sorted(versions.items(), key=lambda kv: _version_key(kv[0]), reverse=True),
            "known": len(rows), "unknown": max(total - len(rows), 0)}


# ---------------------------------------------------------------- data used today
def top_data_today(limit=25):
    """The phones that moved the most data through the VPN today (the panel's local day), biggest first, as their apps
    count it. Also returns the day's total and how many phones used any data. A phone that is connected right now is
    marked online, with the tweak it is on."""
    off = timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])
    today = (utcnow() + off).date()
    rows = UsageDay.query.filter(UsageDay.day == today).all()
    rows = [r for r in rows if (r.down or 0) + (r.up or 0) > 0]
    rows.sort(key=lambda r: -((r.down or 0) + (r.up or 0)))
    all_down, all_up = sum(r.down or 0 for r in rows), sum(r.up or 0 for r in rows)
    top = rows[:limit]
    ids = [r.device for r in top]
    info = {p.device: p for p in PhoneInfo.query.filter(PhoneInfo.device.in_(ids)).all()} if ids else {}
    cutoff = utcnow() - timedelta(seconds=current_app.config["ONLINE_SECONDS"])
    live = {p.device: p for p in Presence.query.filter(Presence.device.in_(ids), Presence.last_seen >= cutoff).all()} if ids else {}
    grand = (all_down + all_up) or 1
    out = []
    for r in top:
        pi = info.get(r.device)
        total = (r.down or 0) + (r.up or 0)
        out.append({"device": r.device[:6], "down": r.down or 0, "up": r.up or 0, "total": total,
                    "pct": round(total * 100 / grand),
                    "phone": phone_name(pi.manufacturer, pi.model) if pi else "",
                    "android": android_label(pi.android, pi.sdk) if pi else "",
                    "online": r.device in live, "tweak": live[r.device].tweak_name if r.device in live else ""})
    return {"rows": out, "phones": len(rows), "down": all_down, "up": all_up, "day": today}


# ---------------------------------------------------------------- all-time total
# All time = every daily record still kept (today's included) + the days already purged ("archive"). There is no separate
# running counter, so whatever "used today" shows is always part of the all-time total.
def _day_sums():
    down, up = db.session.query(func.sum(UsageDay.down), func.sum(UsageDay.up)).one()
    return int(down or 0), int(up or 0)


def all_time_usage():
    down, up = _day_sums()
    return down + int(get_setting("usage_down_archive", "0") or 0), up + int(get_setting("usage_up_archive", "0") or 0)


def start_archive():
    """Once, on an existing database: carry over what the old all-time counter holds beyond the daily records."""
    for way, kept in zip(("down", "up"), _day_sums()):
        if db.session.get(Setting, f"usage_{way}_archive") is None:
            old = int(get_setting(f"usage_{way}_total", "0") or 0)
            set_setting(f"usage_{way}_archive", str(max(0, old - kept)))
    db.session.commit()


def archive_days_before(keep):
    """Delete daily records older than `keep`, adding their bytes to the archive. Only the worker whose delete really
    removed a record adds it, so it is never counted twice."""
    for device, day, down, up in db.session.query(UsageDay.device, UsageDay.day, UsageDay.down, UsageDay.up) \
            .filter(UsageDay.day < keep).all():
        if UsageDay.query.filter_by(device=device, day=day).delete():
            for way, amount in (("down", down), ("up", up)):
                db.session.execute(update(Setting).where(Setting.key == f"usage_{way}_archive")
                                   .values(value=cast(cast(Setting.value, BigInteger) + amount, Text)))
