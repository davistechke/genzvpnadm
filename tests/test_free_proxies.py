import re

import pytest

from app import create_app
from models import FreeProxy, db
from services.proxies import parse_line, parse_many


@pytest.fixture()
def app(tmp_path):
    return create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'t.db'}", "TESTING": True, "SEED_DEFAULT_TWEAK": False,
                       "ADMIN_EMAIL": "boss@x.co", "ADMIN_PASSWORD": "adminpass1"})


def csrf(c, path):
    return re.search(r'name="csrf" value="([^"]+)"', c.get(path).get_data(as_text=True)).group(1)


@pytest.fixture()
def admin(app):
    c = app.test_client()
    assert c.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": csrf(c, "/admin/login")}).status_code == 302
    return c


def test_parser_formats_and_socks4():
    assert parse_line("1.2.3.4:1080") == {"kind": "socks5", "host": "1.2.3.4", "port": 1080, "username": "", "password": ""}
    assert parse_line("1.2.3.4:4145", "socks4")["kind"] == "socks4"
    assert parse_line("socks4://5.6.7.8:4145")["kind"] == "socks4"
    assert parse_line("socks4a://5.6.7.8:4145")["kind"] == "socks4"
    assert parse_line("http://u:p@h.example.com:3128") == {"kind": "http", "host": "h.example.com", "port": 3128, "username": "u", "password": "p"}
    assert parse_line("1.1.1.1:80:bob:se:cret")["password"] == "se:cret"
    assert parse_line("bob:pw:1.1.1.1:80")["host"] == "1.1.1.1"
    for bad in ("", "# note", "nonsense", "1.2.3.4:99999", "ftp://1.2.3.4:21", "1.2.3.4"):
        assert parse_line(bad) is None


def test_parse_many_skips_repeats_and_counts_bad():
    found, bad = parse_many("1.2.3.4:1080\n1.2.3.4:1080\n\nrubbish\nsocks4://5.5.5.5:1081", "socks5")
    assert [p["host"] for p in found] == ["1.2.3.4", "5.5.5.5"] and bad == 1


def test_admin_posts_and_phones_get_the_list(app, admin):
    def post(url, data, page="/admin/?tab=proxies"):
        return admin.post(url, data={"csrf": csrf(admin, page), **data})
    r = post("/admin/proxies", {"lines": "1.2.3.4:1080\nsocks4://5.6.7.8:4145\nrubbish", "kind": "socks5", "country": "ke"})
    assert r.status_code == 302
    assert b"SOCKS4" in admin.get("/admin/?tab=proxies").data
    items = app.test_client().get("/api/v1/proxies").get_json()["proxies"]   # public: no login
    assert sorted((p["type"], p["host"], p["port"]) for p in items) == [("socks4", "5.6.7.8", 4145), ("socks5", "1.2.3.4", 1080)]
    assert all(p["country"] == "KE" for p in items)
    # same list again adds nothing
    post("/admin/proxies", {"lines": "1.2.3.4:1080", "kind": "socks5"})
    with app.app_context():
        assert FreeProxy.query.count() == 2
        pid = FreeProxy.query.filter_by(host="5.6.7.8").one().id
    post(f"/admin/proxies/{pid}/toggle", {})
    assert [p["host"] for p in app.test_client().get("/api/v1/proxies").get_json()["proxies"]] == ["1.2.3.4"]
    post(f"/admin/proxies/{pid}/delete", {})
    post("/admin/proxies/clear", {"which": "all"})
    assert app.test_client().get("/api/v1/proxies").get_json() == {"proxies": []}


def test_list_is_cached_with_etag(app, admin):
    admin.post("/admin/proxies", data={"csrf": csrf(admin, "/admin/?tab=proxies"), "lines": "1.2.3.4:1080"})
    c = app.test_client()
    r = c.get("/api/v1/proxies")
    assert c.get("/api/v1/proxies", headers={"If-None-Match": r.headers["ETag"]}).status_code == 304


def test_panel_needs_login(app):
    c = app.test_client()
    assert c.get("/admin/?tab=proxies").status_code == 302
