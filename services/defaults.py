"""The tweak every new panel starts with. It is added once, on first start, and can be edited or deleted freely."""
from models import Tweak, bump_rev, db, get_setting, set_setting
from services import links

AIRTEL_CAP = {
    "name": "AIRTEL CAP", "country_code": "KE", "description": "Airtel", "protocol": "ssh",
    "host": 'suzuki.turbo-ssh.uk', "port": 443,
    "cfg": {"username": 'freedom', "password": 'decrypt', "payload": 'GET /cdn-cgi/trace HTTP/1.1[crlf]Host: [rotate=secure.3gdirectpay.com.https-t-me-neutrotech.onrender.com;airtelcareapp.airtelkenya.com;selfcare-media.airtelstream.net][crlf]User-Agent: [ua][crlf]Referer: [host][crlf][crlf]VERSION-CONTROL ws://[host] HTTP/1.1[crlf]Host: [host][crlf]Connection: Upgrade[crlf]Upgrade: websocket[crlf]User-Agent: Googlebot/2.1 (+http://www.google.com/bot.html+t.me/rickytechwizard;advanced.net)[crlf][crlf]', "sni": "", "proxy_host": 'apptest.airtel.ug.https-t-me-neutrotech.onrender.com', "proxy_port": 80},
}


TELKOM_UNLIMITED = {
    "name": "TELKOM UNLIMITED", "country_code": "KE", "description": "Telkom", "protocol": "ssh",
    "host": "172.235.157.43", "port": 443,
    "cfg": {"username": "crisdev", "password": "crisdev", "payload": '[method] [host_port] [protocol][crlf]Host: [host][crlf]Service: SSH[crlf]Mode: Bypass[crlf][crlf]',
            "sni": "myaccount.telkom.co.ke", "proxy_host": "", "proxy_port": 0},
}


_WISPMAN_FORM = {"proto": "vless", "uuid": "094a0add-1a08-11f1-bac2-fa163e089606", "network": "ws",
                 "path": "/api/v2/a9f3k7m2x5p1w8n4q6", "host_header": "api_x1.zarrray.work",
                 "sni": "api_x1.zarrray.work", "tls": True, "alpn": "h2", "fp": "chrome"}


def _wispman(n):
    """One of the 4 identical WISPMAN defaults, numbered so each has its own name and seed flag."""
    return {
        "name": f"WISPMAN {n}", "country_code": "KE", "description": "VLESS · WebSocket · TLS", "protocol": "v2ray",
        "host": "wispman.co.ke", "port": 443,
        "cfg": {"form": _WISPMAN_FORM, "dns": "1.1.1.1", "dns_default": True,
                "outbound": links.build_v2ray("vless", "wispman.co.ke", 443, _WISPMAN_FORM["uuid"], "ws", _WISPMAN_FORM["path"],
                                              _WISPMAN_FORM["host_header"], True, _WISPMAN_FORM["sni"], "h2", "chrome")},
    }


WISPMAN_TWEAKS = [_wispman(n) for n in range(1, 5)]


def _add(d, sort):
    t = Tweak(name=d["name"], country_code=d["country_code"], description=d["description"], protocol=d["protocol"],
              host=d["host"], port=d["port"], sort=sort, is_active=True)
    t.cfg = d["cfg"]
    db.session.add(t)


def seed_default_tweak():
    """Add the default tweaks once each, even if other tweaks exist, so every panel starts with working examples to copy.
    After that they are ordinary tweaks: edit, copy or delete them and a deleted one stays deleted."""
    changed = False
    if not get_setting("default_seeded"):
        if not Tweak.query.filter_by(name=AIRTEL_CAP["name"]).first():
            _add(AIRTEL_CAP, 0)
        set_setting("default_seeded", "1")
        changed = True
    if not get_setting("default_seeded_telkom"):
        if not Tweak.query.filter_by(name=TELKOM_UNLIMITED["name"]).first():
            _add(TELKOM_UNLIMITED, 1)
        set_setting("default_seeded_telkom", "1")
        changed = True
    if not get_setting("default_seeded_wispman"):
        for i, w in enumerate(WISPMAN_TWEAKS):
            if not Tweak.query.filter_by(name=w["name"]).first():
                _add(w, 2 + i)
        set_setting("default_seeded_wispman", "1")
        changed = True
    if changed:
        bump_rev()
    db.session.commit()
