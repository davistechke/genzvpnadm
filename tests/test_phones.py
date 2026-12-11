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


# ---------------------------------------------------------------- phone model, Android version, tweaks online
def login(app):
    c = app.test_client()
    tok = re.search(r'name="csrf" value="([^"]+)"', c.get("/admin/login").get_data(as_text=True)).group(1)
    c.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": tok})
    return c


def add_tweaks(app, *names):
    from models import Tweak
    with app.app_context():
        ts = [Tweak(name=n, protocol="ssh", host="h", port=22) for n in names]
        db.session.add_all(ts)
        db.session.commit()
        return [t.id for t in ts]


def report(device, tweak=None, headers=None, **body):
    c = report.client
    return c.post("/api/v1/presence", json={"device": device, "state": "on", "tweak": tweak, "app": "3.2", **body},
                  headers=headers or {})


def test_online_tab_shows_phone_model_android_and_every_connected_tweak(app):
    a, b, unused = add_tweaks(app, "AIRTEL CAP", "SAFARICOM FREE", "NOBODY HERE")
    report.client = app.test_client()
    report("a" * 32, a, manufacturer="samsung", model="SM-A135F", android="13", sdk=33)
    report("b" * 32, a, manufacturer="TECNO", model="TECNO KF6m", sdk=28)          # Android version worked out from the API level
    report("c" * 32, b, model="<script>x</script>", android="14")
    admin = login(app)
    page = admin.get("/admin/?tab=online").get_data(as_text=True)
    assert "Online (3)" in page and re.search(r'<b>3</b><span class="muted">online now', page)
    assert "Samsung SM-A135F" in page and "Android 13" in page
    assert "TECNO KF6m" in page and "Android 9" in page and "Android 14" in page   # maker not repeated in front of the model
    assert "<script>x</script>" not in page                                          # stored cleaned, never as markup
    # every tweak with someone connected is listed with its own count; tweaks nobody uses are not
    table = page.split("Connected by tweak")[1].split("<h3>Phones</h3>")[0]
    assert re.search(r"AIRTEL CAP</td><td><b>2</b></td><td>67%", table)
    assert re.search(r"SAFARICOM FREE</td><td><b>1</b></td>", table) and "NOBODY HERE" not in table
    tweaks = admin.get("/admin/?tab=tweaks").get_data(as_text=True)
    assert re.search(r"AIRTEL CAP.*?<td><b>2</b></td>", tweaks, re.S) and "Online now" in tweaks


def test_phone_details_fall_back_to_the_user_agent_and_are_never_wiped(app):
    report.client = app.test_client()
    ua = {"User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12; Infinix X6816 Build/SP1A.210812.016)"}
    report("a" * 32, headers=ua)                                    # an older app that sends no details
    report("b" * 32, model="Pixel 7", android="14", sdk=34)
    report("b" * 32)                                                # later report without details keeps what we know
    admin = login(app)
    page = admin.get("/admin/?tab=online").get_data(as_text=True)
    assert "Infinix X6816" in page and "Android 12" in page and "Pixel 7" in page and "Android 14" in page
    with app.app_context():
        from models import PhoneInfo
        assert db.session.get(PhoneInfo, "b" * 32).model == "Pixel 7"


def test_stats_tab_breaks_phones_down_by_model_and_android(app):
    report.client = app.test_client()
    for i, (model, android) in enumerate([("SM-A135F", "13"), ("SM-A135F", "13"), ("Pixel 7", "14")]):
        report(f"{i}" * 32, model=model, android=android)
    report("9" * 32)                                                # connected, but no details
    page = login(app).get("/admin/?tab=stats").get_data(as_text=True)
    assert re.search(r"SM-A135F</td><td>2</td>", page) and re.search(r"Android 13</td><td>2</td>", page)
    assert "1 connected before the details were collected" in page
    # disconnecting removes the phone from Online but keeps it in the breakdown
    report("0" * 32, state="off")
    assert "Online (3)" in login(app).get("/admin/?tab=online").get_data(as_text=True)
    assert re.search(r"SM-A135F</td><td>2</td>", login(app).get("/admin/?tab=stats").get_data(as_text=True))


def test_many_phones_behind_one_vpn_address_are_not_refused(app):
    report.client = app.test_client()
    h = {"X-Forwarded-For": "95.1.2.3"}
    codes = {report(f"{i:032x}", headers=h).status_code for i in range(650)}   # more than the old 600/minute ceiling
    assert codes == {204}
    assert "Online (650)" in login(app).get("/admin/?tab=online").get_data(as_text=True)


def test_stats_lists_every_model_not_just_the_top_ten(app):
    report.client = app.test_client()
    for i in range(14):
        report(f"{i:032x}", model=f"PHONE-{i:02d}", android="13")
    admin = login(app)
    stats = admin.get("/admin/?tab=stats").get_data(as_text=True)
    online = admin.get("/admin/?tab=online").get_data(as_text=True)
    for i in range(14):
        assert f"PHONE-{i:02d}" in stats and f"PHONE-{i:02d}" in online


# ---------------------------------------------------------------- tweak health
def attempt(device, tweak, ok, ms=1500, reason=""):
    return report.client.post("/api/v1/attempt", json={"device": device, "tweak": tweak, "ok": ok, "ms": ms, "reason": reason})


def test_health_tab_ranks_tweaks_by_how_often_they_connect(app):
    good, bad, quiet = add_tweaks(app, "GOOD ONE", "BROKEN ONE", "QUIET ONE")
    report.client = app.test_client()
    for i in range(10):
        assert attempt(f"{i:032x}", good, True, ms=2000).status_code == 204
    for i in range(8):
        attempt(f"{i:032x}", bad, i < 2, reason="" if i < 2 else "Timeout")
    attempt("f" * 32, quiet, False, reason="auth failed")
    assert attempt("not valid!", good, True).status_code == 400
    assert attempt("a" * 32, 99999, True).status_code == 204            # unknown tweak: ignored
    page = login(app).get("/admin/?tab=health").get_data(as_text=True)
    assert re.search(r"<b>19</b><span class=\"muted\">connection attempts today", page)
    assert page.index("BROKEN ONE") < page.index("QUIET ONE") < page.index("GOOD ONE")      # worst first
    assert re.search(r"BROKEN ONE</td>\s*<td><span class=\"badge off\">failing", page)
    assert re.search(r"GOOD ONE</td>\s*<td><span class=\"badge on\">good", page)
    assert "timeout (6)" in page and "2.0s" in page


def test_health_attempts_are_limited_per_phone_and_old_ones_expire(app):
    (t,) = add_tweaks(app, "T")
    report.client = app.test_client()
    codes = [attempt("e" * 32, t, True).status_code for _ in range(32)]
    assert codes[:30] == [204] * 30 and 429 in codes[30:]
    from datetime import timedelta
    from models import TweakAttempt, utcnow
    with app.app_context():
        TweakAttempt.query.update({"created_at": utcnow() - timedelta(days=60)})
        db.session.commit()
    page = login(app).get("/admin/?tab=health").get_data(as_text=True)
    assert "No connection attempts yet" in page
