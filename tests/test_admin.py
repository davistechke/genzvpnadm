import base64
import gzip
import io
import json
import re

import pytest

from app import create_app
from models import Admin, Tweak, db


@pytest.fixture()
def app(tmp_path):
    return create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'t.db'}", "TESTING": True, "SEED_DEFAULT_TWEAK": False,
                       "ADMIN_EMAIL": "boss@x.co", "ADMIN_PASSWORD": "adminpass1"})


def csrf(c, path):
    return re.search(r'name="csrf" value="([^"]+)"', c.get(path).get_data(as_text=True)).group(1)


@pytest.fixture()
def admin(app):
    c = app.test_client()
    r = c.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1", "csrf": csrf(c, "/admin/login")})
    assert r.status_code == 302
    return c


def post(c, url, data, page="/admin/", **kw):
    return c.post(url, data={"csrf": csrf(c, page), **data}, **kw)


def bundle(c):
    return c.get("/api/v1/config").get_json()


def test_login_required_and_wrong_password(app):
    c = app.test_client()
    assert c.get("/admin/").status_code == 302
    r = c.post("/admin/login", data={"email": "boss@x.co", "password": "nope", "csrf": csrf(c, "/admin/login")})
    assert r.status_code == 200 and b"Wrong email" in r.data
    assert c.post("/admin/login", data={"email": "boss@x.co", "password": "adminpass1"}).status_code == 400  # no csrf
    assert b"/admin" not in c.get("/").data  # nothing public links to the panel


def test_ssh_tweak_and_public_config(app, admin):
    r = post(admin, "/admin/tweaks/new", {
        "name": "Nairobi SSH", "protocol": "ssh", "country_code": "ke", "host": "1.2.3.4", "port": "22",
        "ssh_username": "u1", "ssh_password": "p1", "ssh_sni": "bug.example.com", "is_active": "1",
        "ssh_payload": "GET / HTTP/1.1[crlf]Host: [host][crlf][crlf]"})
    assert r.status_code == 302
    pub = app.test_client()  # no login at all
    b = bundle(pub)
    s = b["tweaks"][0]
    assert s["protocol"] == "ssh" and s["country"] == "KE" and s["ssh"]["username"] == "u1"
    assert s["ssh"]["sni"] == "bug.example.com" and "outbound" not in s
    assert b["version"] >= 1


def test_etag_gzip_and_revision(app, admin):
    for i in range(6):
        post(admin, "/admin/tweaks/new", {"name": f"S{i}", "protocol": "ssh", "host": "h", "port": "22",
                                           "ssh_username": "u", "is_active": "1"})
    pub = app.test_client()
    r = pub.get("/api/v1/config")
    etag = r.headers["ETag"]
    assert pub.get("/api/v1/config", headers={"If-None-Match": etag}).status_code == 304
    g = pub.get("/api/v1/config", headers={"Accept-Encoding": "gzip"})
    assert g.headers["Content-Encoding"] == "gzip" and len(json.loads(gzip.decompress(g.data))["tweaks"]) == 6
    post(admin, "/admin/tweaks/1/toggle", {})
    assert pub.get("/api/v1/config", headers={"If-None-Match": etag}).status_code == 200
    assert len(bundle(pub)["tweaks"]) == 5  # hidden tweaks are not published


def test_v2ray_wireguard_custom_and_validation(app, admin):
    link = "vless://abc@h.example.com:443?type=ws&security=tls&sni=s.example.com&host=h.example.com&path=%2Fws#MyNode"
    assert post(admin, "/admin/tweaks/new", {"name": "", "protocol": "v2ray", "v2ray_link": link,
                                              "is_active": "1"}).status_code == 302
    r = post(admin, "/admin/tweaks/new", {"name": "Bad", "protocol": "v2ray", "v2ray_link": "http://nope"})
    assert r.status_code == 200 and b"Unsupported link" in r.data
    wg = "[Interface]\nPrivateKey=AAA\nAddress=10.0.0.2/32\n[Peer]\nPublicKey=BBB\nEndpoint=9.9.9.9:51820"
    post(admin, "/admin/tweaks/new", {"name": "UDP", "protocol": "wireguard", "wg_conf": wg, "is_active": "1"})
    post(admin, "/admin/tweaks/new", {"name": "Raw", "protocol": "custom", "host": "x", "port": "1",
                                       "custom_outbound": '{"protocol":"vless","settings":{}}', "is_active": "1"})
    r = post(admin, "/admin/tweaks/new", {"name": "Raw2", "protocol": "custom", "custom_outbound": "[1]"})
    assert b"outbound object" in r.data
    by = {s["name"]: s for s in bundle(app.test_client())["tweaks"]}
    assert by["MyNode"]["outbound"]["tag"] == "proxy" and by["MyNode"]["port"] == 443
    assert by["UDP"]["outbound"]["protocol"] == "wireguard" and by["UDP"]["host"] == "9.9.9.9"
    assert by["Raw"]["outbound"]["tag"] == "proxy"


def test_edit_keeps_link_and_expiry_hides(app, admin):
    link = "trojan://pw@t.example.com:443#T1"
    post(admin, "/admin/tweaks/new", {"name": "T1", "protocol": "trojan_placeholder"})  # invalid type rejected
    post(admin, "/admin/tweaks/new", {"name": "T1", "protocol": "v2ray", "v2ray_link": link, "is_active": "1"})
    with app.app_context():
        sid = Tweak.query.filter_by(name="T1").first().id
    r = post(admin, f"/admin/tweaks/{sid}", {"name": "T1 renamed", "protocol": "v2ray", "v2ray_link": "",
                                              "is_active": "1"}, page=f"/admin/tweaks/{sid}")
    assert r.status_code == 302
    s = bundle(app.test_client())["tweaks"][0]
    assert s["name"] == "T1 renamed" and s["outbound"]["protocol"] == "trojan"
    post(admin, f"/admin/tweaks/{sid}", {"name": "T1", "protocol": "v2ray", "v2ray_link": "", "is_active": "1",
                                          "expires_at": "2020-01-01"}, page=f"/admin/tweaks/{sid}")
    assert bundle(app.test_client())["tweaks"] == []  # expired tweaks disappear on their own


def test_no_servers_anywhere_and_payload_upload(app, admin):
    r = admin.post("/admin/tweaks/new", data={
        "csrf": csrf(admin, "/admin/tweaks/new"), "name": "WS", "protocol": "ssh", "host": "h", "port": "22",
        "ssh_username": "u", "ssh_password": "p", "is_active": "1",
        "payload_file": (io.BytesIO(b"GET / HTTP/1.1[crlf]Host: [host][crlf][crlf]\n"), "p.txt")},
        content_type="multipart/form-data")
    assert r.status_code == 302
    b = bundle(app.test_client())
    assert "servers" not in b and b["tweaks"][0]["ssh"]["payload"].startswith("GET /")
    assert b["tweaks"][0]["ssh"]["host"] == "h" and b["tweaks"][0]["ssh"]["port"] == 22
    binary = admin.post("/admin/tweaks/new", data={"csrf": csrf(admin, "/admin/tweaks/new"), "name": "Bin",
                        "protocol": "ssh", "host": "h", "port": "22", "ssh_username": "u",
                        "payload_file": (io.BytesIO(b"\xff\xfe\x00"), "x.bin")}, content_type="multipart/form-data")
    assert b"not plain text" in binary.data
    assert admin.get("/admin/servers/new").status_code == 404  # the old server screens are gone


def test_old_backup_still_imports(app, admin):
    old = {"format": "genzvpn-config", "servers": [
        {"id": 7, "name": "Old SSH", "country": "ke", "protocol": "ssh", "host": "9.9.9.9", "port": 2222,
         "ssh": {"username": "u", "password": "p", "payload": "", "sni": "", "proxy_host": "", "proxy_port": 0}}],
        "tweaks": [{"id": 1, "name": "overlay", "payload": "x", "server_ids": [7]}]}
    r = admin.post("/admin/import-bundle", data={"csrf": csrf(admin, "/admin/?tab=backup"), "replace": "1",
                   "bundle": (io.BytesIO(json.dumps(old).encode()), "old.json")}, content_type="multipart/form-data")
    assert r.status_code == 302
    ts = bundle(app.test_client())["tweaks"]
    assert [x["name"] for x in ts] == ["Old SSH"] and ts[0]["ssh"]["host"] == "9.9.9.9" and ts[0]["ssh"]["port"] == 2222


def test_quick_import_lines(app, admin):
    vm = "vmess://" + base64.b64encode(json.dumps({"ps": "V", "add": "v.example.com", "port": "443",
                                                   "id": "1-2-3", "net": "tcp"}).encode()).decode()
    r = post(admin, "/admin/import-links", {"lines": f"{vm}\n5.5.5.5:2222@bob:s3cret\nrubbish\n# comment"},
             page="/admin/?tab=import")
    assert r.status_code == 302
    names = {s["name"]: s for s in bundle(app.test_client())["tweaks"]}
    assert names["V"]["protocol"] == "v2ray" and names["SSH 5.5.5.5"]["ssh"]["password"] == "s3cret"
    assert len(names) == 2


def test_export_import_round_trip(app, admin):
    post(admin, "/admin/tweaks/new", {"name": "Hidden", "protocol": "ssh", "host": "h", "port": "22",
                                       "ssh_username": "u"})  # not visible
    post(admin, "/admin/tweaks/new", {"name": "Live", "protocol": "ssh", "host": "h2", "port": "22",
                                       "ssh_username": "u", "is_active": "1"})
    post(admin, "/admin/settings", {"channel_url": "https://whatsapp.com/channel/0029VaABC"}, page="/admin/?tab=settings")
    post(admin, "/admin/notices", {"title": "Welcome", "message": "Hi there"}, page="/admin/?tab=notices")
    exported = admin.get("/admin/export")
    data = json.loads(exported.data)
    assert {s["name"] for s in data["tweaks"]} == {"Hidden", "Live"} and data["channel_url"].endswith("0029VaABC")
    assert data["notifications"][0]["title"] == "Welcome"
    with app.app_context():
        Tweak.query.delete()
        db.session.commit()
    r = admin.post("/admin/import-bundle", data={"csrf": csrf(admin, "/admin/?tab=backup"), "replace": "1",
                   "bundle": (io.BytesIO(exported.data), "c.json")}, content_type="multipart/form-data")
    assert r.status_code == 302
    assert {s["name"] for s in bundle(app.test_client())["tweaks"]} == {"Live"}  # hidden stays hidden
    b = bundle(app.test_client())
    assert b["channel_url"].endswith("0029VaABC") and b["notifications"][0]["message"] == "Hi there"
    bad = admin.post("/admin/import-bundle", data={"csrf": csrf(admin, "/admin/?tab=backup"),
                     "bundle": (io.BytesIO(b'{"nope":1}'), "c.json")}, content_type="multipart/form-data")
    assert bad.status_code == 302


def test_change_password(app, admin):
    post(admin, "/admin/password", {"current": "adminpass1", "new": "newpassword9"}, page="/admin/?tab=settings")
    with app.app_context():
        assert Admin.query.first().check_password("newpassword9")


def test_notifications_and_channel_link_validation(app, admin):
    pub = app.test_client()
    assert bundle(pub)["notifications"] == [] and bundle(pub)["channel_url"] == ""
    post(admin, "/admin/notices", {"title": "One", "message": "first"}, page="/admin/?tab=notices")
    post(admin, "/admin/notices", {"title": "Two", "message": "second"}, page="/admin/?tab=notices")
    post(admin, "/admin/notices", {"title": "", "message": "no title"}, page="/admin/?tab=notices")
    titles = [n["title"] for n in bundle(pub)["notifications"]]
    assert titles == ["Two", "One"]  # newest first, blank title rejected
    r = post(admin, "/admin/settings", {"channel_url": "https://evil.example.com/channel/x"}, page="/admin/?tab=settings",
             follow_redirects=True)
    assert b"does not look like a WhatsApp channel" in r.data and bundle(pub)["channel_url"] == ""
    post(admin, "/admin/settings", {"channel_url": "https://www.whatsapp.com/channel/0029VaXYZ"}, page="/admin/?tab=settings")
    assert bundle(pub)["channel_url"].endswith("0029VaXYZ")
    nid = bundle(pub)["notifications"][0]["id"]
    post(admin, f"/admin/notices/{nid}/delete", {}, page="/admin/?tab=notices")
    assert [n["title"] for n in bundle(pub)["notifications"]] == ["One"]


def test_ssh_form_remote_proxy_and_payload_file(app, admin):
    r = admin.post("/admin/tweaks/new", data={
        "csrf": csrf(admin, "/admin/tweaks/new"), "name": "Proxied", "protocol": "ssh", "host": "9.9.9.9",
        "port": "22", "ssh_username": "u", "ssh_password": "p", "ssh_proxy": "http://proxy.example.com:8080/",
        "is_active": "1", "payload_file": (io.BytesIO(b"CONNECT [host_port] HTTP/1.1[crlf][crlf]\n"), "p.txt")},
        content_type="multipart/form-data")
    assert r.status_code == 302
    ssh = bundle(app.test_client())["tweaks"][0]["ssh"]
    assert ssh["proxy_host"] == "proxy.example.com" and ssh["proxy_port"] == 8080
    assert ssh["payload"].startswith("CONNECT [host_port]") and ssh["username"] == "u" and ssh["password"] == "p"

    page = admin.get("/admin/tweaks/1").get_data(as_text=True)  # the edit form shows it as one host:port box
    assert 'value="proxy.example.com:8080"' in page

    bad = admin.post("/admin/tweaks/new", data={
        "csrf": csrf(admin, "/admin/tweaks/new"), "name": "Bad", "protocol": "ssh", "host": "h", "port": "22",
        "ssh_username": "u", "ssh_proxy": "proxy.example.com:abc"}, content_type="multipart/form-data")
    assert bad.status_code == 200 and b"host:port" in bad.data
    nothing = post(admin, "/admin/tweaks/new", {"name": "Direct", "protocol": "ssh", "host": "h", "port": "22",
                                                 "ssh_username": "u", "is_active": "1"})
    names = {s["name"]: s["ssh"] for s in bundle(app.test_client())["tweaks"]}
    assert names["Direct"]["proxy_host"] == "" and names["Direct"]["proxy_port"] == 0


def test_admin_posts_an_ad_and_the_app_bundle_carries_only_live_ones(app, admin):
    page = "/admin/?tab=ads"
    post(admin, "/admin/ads", {"title": "Hosting offer", "message": "Fast servers", "link_url": "https://example.com/x",
                               "button": "Visit"}, page)
    post(admin, "/admin/ads", {"title": "Bad link", "link_url": "javascript:alert(1)"}, page)   # refused: not https
    ads = bundle(app.test_client())["ads"]
    assert [a["title"] for a in ads] == ["Hosting offer"]
    assert ads[0]["link"] == "https://example.com/x" and ads[0]["button"] == "Visit"
    ad_id = ads[0]["id"]
    post(admin, f"/admin/ads/{ad_id}/toggle", {}, page)                                          # Hide
    assert bundle(app.test_client())["ads"] == []
    post(admin, f"/admin/ads/{ad_id}/toggle", {}, page)                                          # Show again
    assert len(bundle(app.test_client())["ads"]) == 1
    post(admin, f"/admin/ads/{ad_id}/delete", {}, page)
    assert bundle(app.test_client())["ads"] == []


def test_rev_endpoint_tells_phones_when_the_panel_changed(app, admin):
    c = app.test_client()
    first = c.get("/api/v1/rev?since=-1").get_json()["rev"]
    post(admin, "/admin/notices", {"title": "Hello", "message": "x"}, "/admin/?tab=notices")
    now = c.get(f"/api/v1/rev?since={first}").get_json()["rev"]      # no waiting configured in tests: answers at once
    assert now > first and now == bundle(c)["version"]
    assert c.get("/api/v1/rev?since=junk").get_json()["rev"] == now


def test_tweak_dns_is_saved_served_and_validated(app, admin):
    base = {"name": "DNS SSH", "protocol": "ssh", "host": "1.2.3.4", "port": "22", "ssh_username": "u", "is_active": "1"}
    assert post(admin, "/admin/tweaks/new", {**base, "dns": "8.8.8.8"}).status_code == 302
    assert post(admin, "/admin/tweaks/new", {**base, "name": "Plain SSH"}).status_code == 302
    by_name = {t["name"]: t for t in bundle(app.test_client())["tweaks"]}
    assert by_name["DNS SSH"]["dns"] == "8.8.8.8" and by_name["Plain SSH"]["dns"] == ""
    # the edit form shows it again, and clearing the field removes it
    with app.app_context():
        tid = Tweak.query.filter_by(name="DNS SSH").first().id
    assert b'value="8.8.8.8"' in admin.get(f"/admin/tweaks/{tid}").data
    assert post(admin, f"/admin/tweaks/{tid}", {**base, "dns": ""}).status_code == 302
    assert {t["name"]: t for t in bundle(app.test_client())["tweaks"]}["DNS SSH"]["dns"] == ""
    # anything that is not one IPv4 address is refused with a message, and nothing is saved
    for bad in ("dns.google", "8.8.8.8, 1.1.1.1", "999.1.1.1", "tcp://8.8.8.8"):
        r = post(admin, f"/admin/tweaks/{tid}", {**base, "dns": bad})
        assert r.status_code == 200 and b"DNS must be a single IPv4" in r.data


def test_dns_survives_v2ray_edit_backup_and_copy(app, admin):
    link = "vless://11111111-2222-3333-4444-555555555555@v2.example.com:443?type=ws&security=tls&path=%2Fws#V2"
    assert post(admin, "/admin/tweaks/new", {"name": "V2", "protocol": "v2ray", "v2ray_link": link,
                                            "dns": "1.1.1.1", "is_active": "1"}).status_code == 302
    assert bundle(app.test_client())["tweaks"][0]["dns"] == "1.1.1.1"
    with app.app_context():
        tid = Tweak.query.first().id
    post(admin, f"/admin/tweaks/{tid}/duplicate", {})
    with app.app_context():
        assert sorted(t.cfg.get("dns") for t in Tweak.query.all()) == ["1.1.1.1", "1.1.1.1"]
    exported = admin.get("/admin/export").get_json()
    assert all(t["dns"] == "1.1.1.1" for t in exported["tweaks"])


def test_dns_default_flag(app, admin):
    base = {"name": "D", "protocol": "ssh", "host": "1.2.3.4", "port": "22", "ssh_username": "u", "is_active": "1"}
    post(admin, "/admin/tweaks/new", {**base, "dns": "8.8.8.8", "dns_default": "1"})
    post(admin, "/admin/tweaks/new", {**base, "name": "E", "dns": "8.8.8.8"})
    post(admin, "/admin/tweaks/new", {**base, "name": "F", "dns_default": "1"})   # no DNS, so the flag means nothing
    t = {x["name"]: x for x in bundle(app.test_client())["tweaks"]}
    assert t["D"]["dns_default"] is True and t["E"]["dns_default"] is False and t["F"]["dns_default"] is False
    with app.app_context():
        tid = Tweak.query.filter_by(name="D").first().id
    assert b'name="dns_default" value="1" checked' in admin.get(f"/admin/tweaks/{tid}").data
    exported = admin.get("/admin/export").get_json()
    assert {x["name"]: x["dns_default"] for x in exported["tweaks"]}["D"] is True


def test_theme_switch_reaches_the_public_config_and_survives_backup(app, admin, monkeypatch):
    from services import themes
    monkeypatch.setattr(themes, "now_ms", lambda: themes.NEW_YEAR_AT_MS - 10 * 86_400_000)   # ten days before New Year
    assert bundle(app.test_client())["theme"] == "normal"                       # nothing chosen yet
    page = admin.get("/admin/?tab=theme").get_data(as_text=True)
    assert "Christmas" in page and "New Year" in page and "GenzOne" in page
    rev0 = bundle(app.test_client())["version"]
    r = post(admin, "/admin/theme", {"theme": "christmas"}, page="/admin/?tab=theme")
    assert r.status_code == 302
    b = bundle(app.test_client())
    assert b["theme"] == "christmas" and b["version"] > rev0                   # the revision moved, so phones pick it up
    bad = post(admin, "/admin/theme", {"theme": "pink-unicorn"}, page="/admin/?tab=theme")
    assert bad.status_code == 302 and bundle(app.test_client())["theme"] == "christmas"
    exported = json.loads(admin.get("/admin/export").data)
    assert exported["theme"] == "christmas"
    post(admin, "/admin/theme", {"theme": "newyear"}, page="/admin/?tab=theme")
    assert bundle(app.test_client())["theme"] == "newyear"
    r = admin.post("/admin/import-bundle", data={"csrf": csrf(admin, "/admin/?tab=backup"), "replace": "1",
                   "bundle": (io.BytesIO(json.dumps(exported).encode()), "c.json")}, content_type="multipart/form-data")
    assert r.status_code == 302 and bundle(app.test_client())["theme"] == "christmas"
    post(admin, "/admin/theme", {"theme": "normal"}, page="/admin/?tab=theme")
    assert bundle(app.test_client())["theme"] == "normal"                      # switching back is explicit, so phones revert


def test_new_year_switch_is_scheduled_for_every_phone_and_happens_at_midnight(app, admin, monkeypatch):
    from services import themes
    clock = {"now": themes.NEW_YEAR_AT_MS - 3_600_000}                      # one hour before midnight
    monkeypatch.setattr(themes, "now_ms", lambda: clock["now"])
    b = bundle(app.test_client())
    assert b["theme"] == "normal" and b["theme_next"] == {"id": "newyear", "at": themes.NEW_YEAR_AT_MS}
    page = admin.get("/admin/?tab=theme").get_data(as_text=True)
    assert f'data-countdown-at="{themes.NEW_YEAR_AT_MS}"' in page and "Auto-switch every phone" in page
    post(admin, "/admin/theme", {"theme": "christmas"}, page="/admin/?tab=theme")
    b = bundle(app.test_client())
    assert b["theme"] == "christmas" and b["theme_next"]["id"] == "newyear"      # still Christmas now, New Year is planned
    clock["now"] = themes.NEW_YEAR_AT_MS                                         # the stroke of midnight
    b = bundle(app.test_client())
    assert b["theme"] == "newyear" and b["theme_next"] is None
    post(admin, "/admin/theme", {"theme": "normal"}, page="/admin/?tab=theme")   # picked after midnight: the pick stays
    assert bundle(app.test_client())["theme"] == "normal"


def test_new_year_auto_switch_can_be_turned_off(app, admin, monkeypatch):
    from services import themes
    monkeypatch.setattr(themes, "now_ms", lambda: themes.NEW_YEAR_AT_MS - 1000)
    post(admin, "/admin/theme", {"theme": "christmas"}, page="/admin/?tab=theme")
    post(admin, "/admin/theme/auto", {"on": "0"}, page="/admin/?tab=theme")
    b = bundle(app.test_client())
    assert b["theme"] == "christmas" and b["theme_next"] is None
    monkeypatch.setattr(themes, "now_ms", lambda: themes.NEW_YEAR_AT_MS + 5000)
    assert bundle(app.test_client())["theme"] == "christmas"                     # off means off
    post(admin, "/admin/theme/auto", {"on": "1"}, page="/admin/?tab=theme")
    assert bundle(app.test_client())["theme"] == "newyear"                       # on again: the pick predates midnight, so New Year wins
