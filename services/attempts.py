"""Connection-attempt statistics for the admin Stats tab."""
from datetime import datetime, time as dtime, timedelta

from flask import current_app
from sqlalchemy import case, func

from models import ConnectionAttempt, db, utcnow


def _pct(part, whole):
    return round(part * 100 / whole, 1) if whole else 0.0


def windows():
    """Start (in UTC) of today, this week (from Monday) and this month (from the 1st), by the panel's local time."""
    off = timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])
    today = (utcnow() + off).date()
    local = {"today": today, "week": today - timedelta(days=today.weekday()), "month": today.replace(day=1)}
    return {k: datetime.combine(d, dtime.min) - off for k, d in local.items()}


def _summary(since):
    q = db.session.query(
        func.count(ConnectionAttempt.id),
        func.coalesce(func.sum(case((ConnectionAttempt.ok.is_(True), 1), else_=0)), 0),
        func.count(func.distinct(ConnectionAttempt.device)),
    ).filter(ConnectionAttempt.created_at >= since)
    total, ok, phones = q.one()
    ok_phones = db.session.query(func.count(func.distinct(ConnectionAttempt.device))).filter(
        ConnectionAttempt.created_at >= since, ConnectionAttempt.ok.is_(True)).scalar() or 0
    total, ok = int(total or 0), int(ok or 0)
    failed = total - ok
    return {"attempts": total, "ok": ok, "failed": failed, "ok_pct": _pct(ok, total), "failed_pct": _pct(failed, total),
            "phones": int(phones or 0), "phones_ok": int(ok_phones), "phones_failed": int(phones or 0) - int(ok_phones)}


def stats():
    """Today / this week / this month, each with attempts, successes, failures, percentages and phones, plus
    a per-tweak table and the most common failure reasons for this month."""
    win = windows()
    out = {k: _summary(v) for k, v in win.items()}
    month = win["month"]
    rows = db.session.query(
        ConnectionAttempt.tweak_name, func.count(ConnectionAttempt.id),
        func.coalesce(func.sum(case((ConnectionAttempt.ok.is_(True), 1), else_=0)), 0),
    ).filter(ConnectionAttempt.created_at >= month).group_by(ConnectionAttempt.tweak_name).all()
    per_tweak = [{"name": n or "unknown", "attempts": int(t), "ok": int(o), "failed": int(t) - int(o),
                  "ok_pct": _pct(int(o), int(t)), "failed_pct": _pct(int(t) - int(o), int(t))} for n, t, o in rows]
    per_tweak.sort(key=lambda r: -r["attempts"])
    reasons = db.session.query(ConnectionAttempt.reason, func.count(ConnectionAttempt.id)).filter(
        ConnectionAttempt.created_at >= month, ConnectionAttempt.ok.is_(False), ConnectionAttempt.reason != "") \
        .group_by(ConnectionAttempt.reason).order_by(func.count(ConnectionAttempt.id).desc()).limit(5).all()
    out["per_tweak"] = per_tweak
    out["reasons"] = [(r or "unknown", int(n)) for r, n in reasons]
    return out
