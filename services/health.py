"""Tweak health for the admin Health tab: how often each tweak connects successfully, how fast, and why it fails."""
from datetime import datetime, time as dtime, timedelta

from flask import current_app
from sqlalchemy import case, func

from models import Tweak, TweakAttempt, db, utcnow

MIN_FOR_VERDICT = 5      # fewer attempts than this today is too little to call a tweak good or bad


def _pct(part, whole):
    return round(part * 100 / whole, 1) if whole else 0.0


def _window(since):
    """tweak id -> {attempts, ok, phones, avg_ms} for attempts since `since`."""
    rows = db.session.query(
        TweakAttempt.tweak_id, func.count(TweakAttempt.id),
        func.coalesce(func.sum(case((TweakAttempt.ok.is_(True), 1), else_=0)), 0),
        func.count(func.distinct(TweakAttempt.device)),
        func.avg(case((TweakAttempt.ok.is_(True), TweakAttempt.ms), else_=None)),
    ).filter(TweakAttempt.created_at >= since).group_by(TweakAttempt.tweak_id).all()
    return {tid: {"attempts": int(n), "ok": int(ok), "phones": int(ph), "avg_ms": int(avg) if avg else 0}
            for tid, n, ok, ph, avg in rows}


def _top_reasons(since):
    """tweak id -> the most common failure reason since `since`, with how many times."""
    rows = db.session.query(TweakAttempt.tweak_id, TweakAttempt.reason, func.count(TweakAttempt.id)).filter(
        TweakAttempt.created_at >= since, TweakAttempt.ok.is_(False)).group_by(TweakAttempt.tweak_id, TweakAttempt.reason).all()
    best = {}
    for tid, reason, n in rows:
        if tid not in best or n > best[tid][1]:
            best[tid] = (reason or "unknown", int(n))
    return best


def stats():
    off = timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])
    today = (utcnow() + off).date()
    start_today = datetime.combine(today, dtime.min) - off
    start_week = datetime.combine(today - timedelta(days=6), dtime.min) - off      # today and the 6 days before
    day, week, reasons = _window(start_today), _window(start_week), _top_reasons(start_week)
    names = {t.id: t.name for t in Tweak.query.all()}
    rows = []
    for tid, w in week.items():
        d = day.get(tid, {"attempts": 0, "ok": 0, "phones": 0, "avg_ms": 0})
        today_pct = _pct(d["ok"], d["attempts"])
        if d["attempts"] < MIN_FOR_VERDICT:
            verdict = "quiet"
        elif today_pct < 50:
            verdict = "failing"
        elif today_pct < 80:
            verdict = "shaky"
        else:
            verdict = "good"
        reason = reasons.get(tid)
        rows.append({"name": names.get(tid, "(deleted tweak)"), "deleted": tid not in names, "verdict": verdict,
                     "today": d["attempts"], "today_pct": today_pct,
                     "week": w["attempts"], "week_pct": _pct(w["ok"], w["attempts"]), "phones": w["phones"],
                     "avg_s": round(w["avg_ms"] / 1000, 1) if w["avg_ms"] else 0,
                     "reason": f"{reason[0]} ({reason[1]})" if reason else ""})
    order = {"failing": 0, "shaky": 1, "quiet": 2, "good": 3}
    rows.sort(key=lambda r: (order[r["verdict"]], -r["week"]))
    t_att, t_ok = sum(d["attempts"] for d in day.values()), sum(d["ok"] for d in day.values())
    phones_today = db.session.query(func.count(func.distinct(TweakAttempt.device))).filter(TweakAttempt.created_at >= start_today).scalar() or 0
    return {"rows": rows, "attempts_today": t_att, "ok_pct_today": _pct(t_ok, t_att), "phones_today": int(phones_today)}
