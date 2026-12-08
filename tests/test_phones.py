import re

import pytest

from app import create_app
from models import PhoneSeen, db


@pytest.fixture()
def app(tmp_path):
    return create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'t.db'}", "TESTING": True, "SEED_DEFAULT_TWEAK": False,
                       "ADMIN_EMAIL": "boss@x.co", "ADMIN_PASSWORD": "adminpass1"})


def connect(c, device, state="on"):
    return c.post("/api/v1/presence", json={"device": device, "state": state, "tweak": 0, "app": "3.1.1.0"})


def test_phones_counted_once_when_they_connect(app):
    c = app.test_client()
    for d in ("a" * 32, "b" * 32):
        assert connect(c, d).status_code == 204
    assert connect(c, "a" * 32).status_code == 204          # same phone reports again: still one phone
    assert connect(c, "c" * 32, state="off").status_code == 204   # disconnecting is not a connection
    with app.app_context():
        from services.phones import stats
        assert stats() == {"today": 2, "week": 2, "total": 2}
        row = db.session.get(PhoneSeen, "a" * 32)
        from datetime import timedelta
        row.last_connected -= timedelta(days=40)             # connected long ago: all-time only
        db.session.commit()
        assert stats() == {"today": 1, "week": 1, "total": 2}


def test_stats_tab_shows_the_three_numbers(app):
    c = app.test_client()
    connect(c, "a" * 32)
    tok = re.search(r'name="csrf" value="([^"]+)"', c.get("/admin/login").get_data(as_text=True)).group(1)
    c.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": tok})
    page = c.get("/admin/?tab=stats").get_data(as_text=True)
    assert "phones connected today" in page and "this week" in page and "all time" in page
    assert "successful" not in page
