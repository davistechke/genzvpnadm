import re
from datetime import timedelta

import pytest

from app import create_app
from models import PresenceUsage, UsageDay, UsageSession, db, utcnow

MB = 1024 * 1024


@pytest.fixture()
def app(tmp_path):
    return create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'t.db'}", "TESTING": True, "SEED_DEFAULT_TWEAK": False,
                       "ADMIN_EMAIL": "boss@x.co", "ADMIN_PASSWORD": "adminpass1"})


def beat(c, device, down, up, sid="s1", state="on", **extra):
    return c.post("/api/v1/presence", json={"device": device, "state": state, "tweak": 0, "app": "3.2", "down": down,
                                            "up": up, "sid": sid, **extra})


def login(app):
    c = app.test_client()
    tok = re.search(r'name="csrf" value="([^"]+)"', c.get("/admin/login").get_data(as_text=True)).group(1)
    c.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": tok})
    return c


def today_rows(app):
    with app.app_context():
        from services.phones import top_data_today
        return top_data_today()


def test_day_total_adds_only_what_is_new_in_a_session(app):
    c = app.test_client()
    beat(c, "12" * 16, 10 * MB, 1 * MB)
    beat(c, "12" * 16, 30 * MB, 3 * MB)
    beat(c, "12" * 16, 30 * MB, 3 * MB)             # the same report again adds nothing
    t = today_rows(app)
    assert t["rows"][0]["down"] == 30 * MB and t["rows"][0]["up"] == 3 * MB and t["phones"] == 1


def test_a_gap_that_drops_the_presence_row_does_not_count_the_session_twice(app):
    c = app.test_client()
    beat(c, "14" * 16, 50 * MB, 5 * MB)
    from models import Presence
    with app.app_context():                         # the phone was silent for over an hour: presence and usage rows purged
        Presence.query.delete()
        PresenceUsage.query.delete()
        db.session.commit()
    beat(c, "14" * 16, 60 * MB, 6 * MB)             # same session carries on
    assert today_rows(app)["rows"][0]["down"] == 60 * MB


def test_a_new_session_starts_from_zero_and_adds_to_the_day(app):
    c = app.test_client()
    beat(c, "16" * 16, 20 * MB, 2 * MB, sid="one")
    beat(c, "16" * 16, 25 * MB, 3 * MB, sid="one", state="off")
    beat(c, "16" * 16, 4 * MB, 1 * MB, sid="two")
    beat(c, "16" * 16, 6 * MB, 1 * MB, sid="two")
    r = today_rows(app)["rows"][0]
    assert r["down"] == 31 * MB and r["up"] == 4 * MB


def test_old_apps_without_a_session_id_still_count(app):
    c = app.test_client()
    c.post("/api/v1/presence", json={"device": "18" * 16, "state": "on", "tweak": 0, "down": 8 * MB, "up": MB})
    c.post("/api/v1/presence", json={"device": "18" * 16, "state": "on", "tweak": 0, "down": 12 * MB, "up": MB})
    assert today_rows(app)["rows"][0]["down"] == 12 * MB


def test_ranking_biggest_first_with_phone_model_and_online_state(app):
    c = app.test_client()
    beat(c, "1a" * 16, 5 * MB, MB, manufacturer="samsung", model="SM-A135F", android="13", sdk=33)
    beat(c, "1b" * 16, 90 * MB, 9 * MB, manufacturer="Tecno", model="KG5", android="12", sdk=31)
    beat(c, "1b" * 16, 95 * MB, 9 * MB, state="off")
    t = today_rows(app)
    assert [r["device"] for r in t["rows"]] == ["1b1b1b", "1a1a1a"]
    assert t["rows"][0]["online"] is False and t["rows"][1]["online"] is True
    page = login(app).get("/admin/?tab=online").get_data(as_text=True)
    assert "Most data used today" in page and "Tecno KG5" in page and "104.0 MB" in page and "Samsung SM-A135F" in page


def test_yesterday_is_not_counted_today(app):
    c = app.test_client()
    beat(c, "1c" * 16, 10 * MB, MB)
    with app.app_context():
        r = UsageDay.query.first()
        r.day = r.day - timedelta(days=1)
        db.session.commit()
    assert today_rows(app)["rows"] == []
    assert "No data has been counted today yet" in login(app).get("/admin/?tab=online").get_data(as_text=True)


def test_old_day_totals_and_silent_sessions_are_purged(app):
    c = app.test_client()
    beat(c, "1e" * 16, MB, MB)
    with app.app_context():
        UsageDay.query.first().day -= timedelta(days=200)
        UsageSession.query.first().updated_at = utcnow() - timedelta(days=10)
        db.session.commit()
    from routes.common import clear_failures
    clear_failures("usage:purge")                  # the purge runs at most once an hour per process
    beat(c, "1f" * 16, MB, MB)                      # any report triggers the hourly purge
    with app.app_context():
        assert UsageDay.query.filter_by(device="1e" * 16).count() == 0
        assert UsageSession.query.filter_by(device="1e" * 16).count() == 0


def all_time(app):
    with app.app_context():
        from services.phones import all_time_usage
        return all_time_usage()


def test_all_time_moves_with_today_and_keeps_purged_days(app):
    c = app.test_client()
    beat(c, "2a" * 16, 10 * MB, MB)
    assert all_time(app) == (10 * MB, MB)
    with app.app_context():
        UsageDay.query.first().day -= timedelta(days=200)
        db.session.commit()
    from routes.common import clear_failures
    clear_failures("usage:purge")
    beat(c, "2b" * 16, 5 * MB, MB)
    assert all_time(app) == (15 * MB, 2 * MB)
    assert today_rows(app)["down"] == 5 * MB


def test_old_counter_history_is_carried_over_once(app):
    from models import Setting, set_setting
    from services.phones import start_archive
    beat(app.test_client(), "2c" * 16, 10 * MB, MB)
    with app.app_context():
        Setting.query.filter(Setting.key.like("usage_%")).delete(synchronize_session=False)
        set_setting("usage_down_total", str(100 * MB))
        set_setting("usage_up_total", "0")             # an old counter that had fallen behind
        db.session.commit()
        start_archive()
        start_archive()
    assert all_time(app) == (100 * MB, MB)
