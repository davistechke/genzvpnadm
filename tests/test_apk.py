import io
import os
import re
import zipfile

import pytest

from app import create_app
from models import CHUNK, ApkChunk, ApkDownload, ApkRelease, db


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


def fake_apk(extra=b"", pad=0):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("AndroidManifest.xml", b"<manifest/>")
        z.writestr("classes.dex", b"dex" + extra + os.urandom(pad))
    return buf.getvalue()


def upload(c, version="1.0.0", data=None, **form):
    f = {"csrf": csrf(c, "/admin/?tab=app"), "app_name": "GenzVPN", "version": version, "is_published": "1", **form}
    if data is not None:
        f["apk"] = (io.BytesIO(data), "genzvpn.apk")
    return c.post("/admin/app/upload", data=f, content_type="multipart/form-data", follow_redirects=True)


def test_home_says_coming_soon_until_an_apk_is_published(app, admin):
    anon = app.test_client()
    page = anon.get("/").get_data(as_text=True)
    assert "Android app coming soon" in page and "Download for Android" not in page
    assert anon.get("/download").status_code == 404
    r = upload(admin, "1.0.0", fake_apk(), notes="First release")
    assert b"home page now shows the download button" in r.data
    page = anon.get("/").get_data(as_text=True)
    assert "Download for Android" in page and "Android app coming soon" not in page
    assert "First release" in page and "How to install" in page and "tweaks online" in page


def test_download_returns_exact_file_and_counts_people(app, admin):
    apk = fake_apk(pad=5 * 1024 * 1024)               # spans three database pieces
    upload(admin, "2.0.0", apk)
    with app.app_context():
        assert ApkChunk.query.count() == -(-len(apk) // CHUNK)
        rid = ApkRelease.query.one().id

    def get(path="/download", ip="10.0.0.1", **h):
        return app.test_client().get(path, environ_overrides={"REMOTE_ADDR": ip}, headers={"User-Agent": "Chrome", **h})

    d = get()
    assert d.status_code == 200 and d.data == apk and int(d.headers["Content-Length"]) == len(apk)
    assert d.headers["Content-Type"].startswith("application/vnd.android.package-archive")
    assert "genzvpn-2.0.0.apk" in d.headers["Content-Disposition"] and d.headers["Accept-Ranges"] == "bytes"
    get(); get(ip="10.0.0.2"); get(f"/download/{rid}", ip="10.0.0.3")
    # a resumed download is served from the right byte and is not counted again
    cut = CHUNK + 123
    p = get(Range=f"bytes={cut}-")
    assert p.status_code == 206 and p.data == apk[cut:] and p.headers["Content-Range"] == f"bytes {cut}-{len(apk)-1}/{len(apk)}"
    mid = get(Range=f"bytes={CHUNK - 5}-{CHUNK + 4}")
    assert mid.status_code == 206 and mid.data == apk[CHUNK - 5:CHUNK + 5]
    assert get(Range="bytes=-100").data == apk[-100:]
    assert get(Range=f"bytes={len(apk) + 10}-").status_code == 416
    assert app.test_client().head("/download").status_code == 200
    page = admin.get("/admin/?tab=app").get_data(as_text=True)
    assert re.search(r"<b>4</b><span class=\"muted\">downloads", page) and re.search(r"<b>3</b><span class=\"muted\">people", page)
    with app.app_context():
        assert ApkDownload.query.count() == 4
        assert all("10.0.0" not in x.visitor for x in ApkDownload.query)


def test_rejects_bad_uploads(app, admin):
    assert b"not an Android APK" in upload(admin, "1", b"just text").data
    r = admin.post("/admin/app/upload", data={"csrf": csrf(admin, "/admin/?tab=app"), "app_name": "A", "version": "1",
                   "apk": (io.BytesIO(fake_apk()), "app.exe")}, content_type="multipart/form-data", follow_redirects=True)
    assert b"must end in .apk" in r.data
    assert b"Choose the APK file" in upload(admin, "1").data
    with app.app_context():
        assert ApkRelease.query.count() == 0 and ApkChunk.query.count() == 0


def test_hide_latest_and_delete(app, admin):
    upload(admin, "1.0.0", fake_apk(b"a"))
    upload(admin, "2.0.0", fake_apk(b"b"))
    with app.app_context():
        new = ApkRelease.query.filter_by(version="2.0.0").one().id
        old = ApkRelease.query.filter_by(version="1.0.0").one().id
    anon = app.test_client()
    assert b"dexb" in anon.get("/latest").data
    admin.post(f"/admin/app/{new}/toggle", data={"csrf": csrf(admin, "/admin/?tab=app")})
    assert anon.get(f"/download/{new}").status_code == 404 and b"dexa" in anon.get("/download").data
    assert "Older versions" not in anon.get("/").get_data(as_text=True)
    admin.post(f"/admin/app/{old}/delete", data={"csrf": csrf(admin, "/admin/?tab=app")})
    admin.post(f"/admin/app/{new}/toggle", data={"csrf": csrf(admin, "/admin/?tab=app")})
    with app.app_context():
        assert ApkRelease.query.count() == 1 and ApkChunk.query.filter_by(release_id=old).count() == 0


def test_edit_replaces_the_file(app, admin):
    upload(admin, "1.0", fake_apk(b"one"))
    with app.app_context():
        rid = ApkRelease.query.one().id
    new = fake_apk(b"two")
    admin.post(f"/admin/app/{rid}", data={"csrf": csrf(admin, f"/admin/app/{rid}"), "app_name": "GenzVPN", "version": "1.1",
               "notes": "n", "is_published": "1", "apk": (io.BytesIO(new), "x.apk")}, content_type="multipart/form-data")
    assert app.test_client().get("/download").data == new
    with app.app_context():
        r = ApkRelease.query.one()
        assert r.version == "1.1" and r.size == len(new)


def test_apk_admin_needs_login_and_other_uploads_stay_small(app, admin):
    anon = app.test_client()
    assert anon.post("/admin/app/upload", data={}).status_code in (302, 400)
    big = admin.post("/admin/import-bundle", data={"csrf": csrf(admin, "/admin/?tab=backup"),
                     "bundle": (io.BytesIO(b"x" * (3 * 1024 * 1024)), "b.json")}, content_type="multipart/form-data")
    assert big.status_code == 413


# ---------------------------------------------------------------- who is online
def beat(app, device="a1b2c3d4e5f60718", ip="41.80.1.2", **body):
    data = {"device": device, "state": "on", "tweak": None, "exit_ip": "", "app": "2.0", **body}
    return app.test_client().post("/api/v1/presence", json=data, headers={"X-Forwarded-For": ip})


def test_admin_sees_who_is_online_and_on_which_tweak(app, admin):
    from models import Presence, Tweak
    with app.app_context():
        t = Tweak(name="AIRTEL CAP", protocol="ssh", host="h", port=22)
        db.session.add(t)
        db.session.commit()
        tid = t.id
    assert beat(app, tweak=tid, exit_ip="95.1.2.3").status_code == 204
    assert beat(app, device="ffffffffffffffff", ip="105.9.9.9", tweak=tid).status_code == 204
    assert beat(app, tweak=tid, exit_ip="95.1.2.3").status_code == 204        # same phone again: still one
    page = admin.get("/admin/?tab=online").get_data(as_text=True)
    assert "Online (2)" in page and "AIRTEL CAP" in page
    assert "41.80.1.2" in page and "105.9.9.9" in page and "95.1.2.3" in page
    assert re.search(r"<b>2</b><span class=\"muted\">online now", page) and 'http-equiv="refresh"' in page
    assert beat(app, state="off").status_code == 204                          # disconnecting removes the phone at once
    assert "Online (1)" in admin.get("/admin/?tab=online").get_data(as_text=True)


def test_presence_rejects_bad_input_and_expires(app, admin):
    from datetime import timedelta
    from models import Presence, utcnow
    assert beat(app, device="not valid!").status_code == 400
    beat(app, exit_ip="<script>alert(1)</script>")
    with app.app_context():
        assert Presence.query.one().exit_ip == ""                              # only real addresses are kept
    with app.app_context():
        Presence.query.one().last_seen = utcnow() - timedelta(seconds=200)
        db.session.commit()
    assert "Online (0)" in admin.get("/admin/?tab=online").get_data(as_text=True)   # silent for too long: not online
    with app.app_context():
        Presence.query.one().last_seen = utcnow() - timedelta(hours=2)
        db.session.commit()
    beat(app, device="0000000000000001")
    with app.app_context():
        assert [p.device for p in Presence.query] == ["0000000000000001"]     # an hour of silence is purged


def test_presence_uses_the_reported_phone_address_and_limits_per_phone(app, admin):
    # many phones reach the server through the same VPN address; each phone is limited on its own
    codes = [beat(app, device="bbbbbbbbbbbbbbbb", ip="95.1.2.3").status_code for _ in range(14)]
    assert codes[:12] == [204] * 12 and 429 in codes[12:]
    assert beat(app, device="cccccccccccccccc", ip="95.1.2.3", phone_ip="10.0.144.164").status_code == 204
    page = admin.get("/admin/?tab=online").get_data(as_text=True)
    assert "10.0.144.164" in page                       # shown instead of the shared VPN address
    assert beat(app, device="dddddddddddddddd", ip="95.1.2.3", phone_ip="not-an-ip").status_code == 204
    assert "95.1.2.3" in admin.get("/admin/?tab=online").get_data(as_text=True)   # falls back to what the server saw


def test_online_tab_needs_login(app):
    assert app.test_client().get("/admin/?tab=online").status_code == 302


def test_admin_address_without_slash_works(app, admin):
    anon = app.test_client()
    r = anon.get("/admin")
    assert r.status_code in (301, 302, 308) or r.status_code == 200      # must never be a server error
    assert anon.get("/admin", follow_redirects=True).status_code == 200  # ends on the sign-in page
    assert admin.get("/admin", follow_redirects=True).status_code == 200  # signed in: ends on the panel


def test_admin_sees_data_used_by_people_online_and_the_all_time_total(app, admin):
    MB = 1024 * 1024
    beat(app, down=10 * MB, up=2 * MB)
    beat(app, device="ffffffffffffffff", ip="105.9.9.9", down=5 * MB, up=1 * MB)
    beat(app, down=30 * MB, up=4 * MB)                       # the first phone keeps going: only the difference is added
    page = admin.get("/admin/?tab=online").get_data(as_text=True)
    assert "30.0 MB" in page                                   # that phone's own download column
    assert "↓ 35.0 MB" in page and "↑ 5.0 MB" in page         # people online now: 30+5 down, 4+1 up
    assert "<b>40.0 MB</b>" in page                            # all-time total: 35 down + 5 up
    beat(app, down=2 * MB, up=0)                               # a counter that went backwards starts again from zero
    beat(app, state="off", down=3 * MB, up=1 * MB)             # goodbye carries the final figures
    page = admin.get("/admin/?tab=online").get_data(as_text=True)
    assert "↓ 5.0 MB" in page and "<b>44.0 MB</b>" in page     # one phone left; totals 38 down + 6 up
    assert beat(app, down="junk", up=-5).status_code == 204    # bad numbers count as zero, not an error


def test_update_swaps_file_and_version_but_keeps_download_count(app, admin):
    upload(admin, "1.0.0", fake_apk(b"one"))
    with app.app_context():
        rid = ApkRelease.query.one().id
    for _ in range(3):
        app.test_client().get("/download")
    new = fake_apk(b"two", pad=3 * 1024 * 1024)
    page = admin.get(f"/admin/app/{rid}/update")
    assert page.status_code == 200 and b"3 downloads" in page.data
    r = admin.post(f"/admin/app/{rid}/update", data={"csrf": csrf(admin, f"/admin/app/{rid}/update"), "version": "1.1.0",
                   "apk": (io.BytesIO(new), "x.apk")}, content_type="multipart/form-data", follow_redirects=True)
    assert b"Updated GenzVPN from v1.0.0 to v1.1.0" in r.data
    assert app.test_client().get("/download").data == new
    with app.app_context():
        r = ApkRelease.query.one()
        assert r.version == "1.1.0" and r.size == len(new) and r.downloads == 4 and r.id == rid
        assert ApkDownload.query.count() == 4
        assert ApkChunk.query.count() == -(-len(new) // CHUNK)


def test_update_needs_version_and_a_real_apk(app, admin):
    upload(admin, "1.0.0", fake_apk(b"one"))
    with app.app_context():
        rid = ApkRelease.query.one().id
    def post(version, data):
        f = {"csrf": csrf(admin, f"/admin/app/{rid}/update"), "version": version}
        if data is not None:
            f["apk"] = (io.BytesIO(data), "x.apk")
        return admin.post(f"/admin/app/{rid}/update", data=f, content_type="multipart/form-data", follow_redirects=True)
    assert b"Type the new version" in post("", fake_apk()).data
    assert b"Choose the new APK" in post("2", None).data
    assert b"not an Android APK" in post("2", b"text").data
    with app.app_context():
        r = ApkRelease.query.one()
        assert r.version == "1.0.0" and ApkChunk.query.count() == 1
