import re

import pytest

from app import create_app


@pytest.fixture()
def app(tmp_path):
    return create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'t.db'}", "TESTING": True, "SEED_DEFAULT_TWEAK": False,
                       "ADMIN_EMAIL": "boss@x.co", "ADMIN_PASSWORD": "adminpass1"})


def csrf(c, path):
    return re.search(r'name="csrf" value="([^"]+)"', c.get(path).get_data(as_text=True)).group(1)


def test_own_tweak_is_counted_without_revealing_anything(app):
    c = app.test_client()
    for dev, kind in (("a" * 32, "ssh"), ("b" * 32, "v2ray"), ("c" * 32, "weird")):
        r = c.post("/api/v1/presence", json={"device": dev, "state": "on", "tweak": -4, "own_kind": kind, "exit_ip": "9.9.9.9"})
        assert r.status_code in (200, 204)
    admin = app.test_client()
    admin.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": csrf(admin, "/admin/login")})
    online = admin.get("/admin/?tab=online").get_data(as_text=True)
    assert "Own tweak (SSH)" in online and "Own tweak (V2Ray)" in online and "Own tweak (other)" in online
    tweaks = admin.get("/admin/?tab=tweaks").get_data(as_text=True)
    assert "Users&#39; own tweaks" in tweaks or "Users' own tweaks" in tweaks
    assert re.search(r"own tweaks.*?<b>3</b>", tweaks, re.S | re.I)


def test_connected_own_tweak_forwards_its_name_and_full_details(app):
    c = app.test_client()
    detail = {"host": "203.0.113.5", "port": "443", "ssh_user": "bob", "ssh_pass": "s3cret", "ssh_proxy": "9.9.9.9:80"}
    r = c.post("/api/v1/presence", json={"device": "d" * 32, "state": "on", "tweak": -4, "own_kind": "ssh",
                                         "own_name": "My home SSH", "own_detail": detail, "exit_ip": "1.2.3.4"})
    assert r.status_code in (200, 204)
    admin = app.test_client()
    admin.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": csrf(admin, "/admin/login")})
    online = admin.get("/admin/?tab=online").get_data(as_text=True)
    assert "Own tweak (SSH)" in online and "My home SSH" in online
    assert "203.0.113.5" in online and "s3cret" in online and "9.9.9.9:80" in online


def test_failed_own_tweak_attempt_is_only_counted(app):
    c = app.test_client()
    for dev in ("e" * 32, "f" * 32):
        r = c.post("/api/v1/attempt", json={"device": dev, "tweak": -4, "own_kind": "ssh", "ok": False, "reason": "timeout"})
        assert r.status_code in (200, 204)
    # a second failure from the same phone as "e"*32 should not add a second device to the count
    c.post("/api/v1/attempt", json={"device": "e" * 32, "tweak": -4, "own_kind": "ssh", "ok": False, "reason": "auth failed"})
    admin = app.test_client()
    admin.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": csrf(admin, "/admin/login")})
    tweaks = admin.get("/admin/?tab=tweaks").get_data(as_text=True)
    assert re.search(r"<b>3</b>\s*<span class=\"muted\">failed connection attempts", tweaks)
    assert re.search(r"<b>2</b>\s*<span class=\"muted\">phones with at least one failed attempt", tweaks)
    # no host, login or config leaks through the failed-attempt path
    assert "timeout" not in tweaks and "s3cret" not in tweaks
