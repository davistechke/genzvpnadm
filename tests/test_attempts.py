import re
import time

import pytest

from app import create_app
from models import ConnectionAttempt, Tweak, db

DEV_A, DEV_B = "a" * 32, "b" * 32


@pytest.fixture()
def app(tmp_path):
    return create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'t.db'}", "TESTING": True, "SEED_DEFAULT_TWEAK": False,
                       "ADMIN_EMAIL": "boss@x.co", "ADMIN_PASSWORD": "adminpass1"})


@pytest.fixture()
def admin(app):
    c = app.test_client()
    tok = re.search(r'name="csrf" value="([^"]+)"', c.get("/admin/login").get_data(as_text=True)).group(1)
    assert c.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": tok}).status_code == 302
    return c


def report(c, device, items, **kw):
    return c.post("/api/v1/attempts", json={"device": device, "app": "3.1.1.0", "attempts": items}, **kw)


def now_ms():
    return int(time.time() * 1000)


def test_attempts_are_counted_with_percentages(app, admin):
    with app.app_context():
        db.session.add(Tweak(name="WISPMAN", protocol="v2ray"))
        db.session.commit()
    c = app.test_client()
    assert report(c, DEV_A, [{"tweak": 1, "ok": True, "at": now_ms()}, {"tweak": 1, "ok": False, "reason": "timeout", "at": now_ms()}]).status_code == 204
    assert report(c, DEV_B, [{"tweak": -2, "ok": False, "reason": "timeout"}, {"tweak": 1, "ok": True}]).status_code == 204
    with app.app_context():
        from services.attempts import stats
        s = stats()
    for key in ("today", "week", "month"):
        assert s[key]["attempts"] == 4 and s[key]["ok"] == 2 and s[key]["failed"] == 2
        assert s[key]["ok_pct"] == 50.0 and s[key]["failed_pct"] == 50.0
        assert s[key]["phones"] == 2 and s[key]["phones_ok"] == 2 and s[key]["phones_failed"] == 0
    assert {r["name"] for r in s["per_tweak"]} == {"WISPMAN", "Auto"}
    assert s["reasons"] == [("timeout", 2)]
    page = admin.get("/admin/?tab=stats").get_data(as_text=True)
    assert "50.0%" in page and "WISPMAN" in page and "timeout" in page


def test_an_untrusted_old_timestamp_counts_as_now(app):
    c = app.test_client()
    twenty_days_ago = now_ms() - 20 * 86_400_000
    assert report(c, DEV_A, [{"tweak": 1, "ok": True, "at": twenty_days_ago}]).status_code == 204
    with app.app_context():
        assert ConnectionAttempt.query.count() == 1
        # a timestamp older than 10 days is not trusted: it counts as now
        row = ConnectionAttempt.query.one()
        assert (row.created_at - __import__("models").utcnow()).total_seconds() > -60


def test_bad_reports_are_rejected(app):
    c = app.test_client()
    assert report(c, "not-a-device", []).status_code == 400
    assert c.post("/api/v1/attempts", json={"device": DEV_A, "attempts": "x"}).status_code == 400
    assert report(c, DEV_A, [{"tweak": "x", "ok": "yes", "reason": "r" * 500}, "junk"]).status_code == 204
    with app.app_context():
        row = ConnectionAttempt.query.one()
        assert row.ok is False and len(row.reason) == 120   # only a real JSON true counts as success


def test_stats_page_needs_login(app):
    assert app.test_client().get("/admin/?tab=stats").status_code == 302
