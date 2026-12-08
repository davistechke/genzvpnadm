"""How many different phones connected today, this week and ever (the admin Stats tab)."""
from datetime import datetime, time as dtime, timedelta

from flask import current_app
from sqlalchemy import func

from models import PhoneSeen, db, utcnow


def stats():
    """A phone counts for today / this week if it connected at least once since then; `total` is every phone ever."""
    off = timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])
    today = (utcnow() + off).date()
    start = lambda d: datetime.combine(d, dtime.min) - off
    count = lambda since: db.session.query(func.count(PhoneSeen.device)).filter(PhoneSeen.last_connected >= since).scalar() or 0
    return {"today": count(start(today)), "week": count(start(today - timedelta(days=today.weekday()))),
            "total": db.session.query(func.count(PhoneSeen.device)).scalar() or 0}
