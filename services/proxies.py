"""Free proxies the admin posts for the app's Proxy screen: reading what the admin pastes, and the list the app downloads."""
import re

from models import FreeProxy

KINDS = ("socks4", "socks5", "http", "https")
LABELS = {"socks4": "SOCKS4", "socks5": "SOCKS5", "http": "HTTP", "https": "HTTPS"}
MAX_LIST = 200   # the most the app is sent: keeps the download small on weak data

_SCHEMES = {"socks4": "socks4", "socks4a": "socks4", "socks5": "socks5", "socks5h": "socks5", "socks": "socks5",
            "http": "http", "https": "https"}
_HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


def _port(text):
    try:
        n = int(text)
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= 65535 else None


def _host_port(text):
    host, sep, port = text.rpartition(":")
    return (host, _port(port)) if sep and _HOST.match(host) and _port(port) else None


def parse_line(line, default_kind="socks5"):
    """One proxy line -> dict(kind, host, port, username, password), or None if it cannot be read.

    Understands host:port, host:port:user:pass, user:pass@host:port, host:port@user:pass and user:pass:host:port,
    each with an optional socks4:// socks5:// http:// https:// in front (the front wins over the default kind).
    """
    s = (line or "").strip()
    if not s or s.startswith("#"):
        return None
    kind = default_kind if default_kind in KINDS else "socks5"
    m = re.match(r"^([A-Za-z0-9]+)://", s)
    if m:
        kind = _SCHEMES.get(m.group(1).lower())
        if not kind:
            return None
        s = s[m.end():]
    s = s.rstrip("/")
    user = pw = ""
    if "@" in s:
        left, right = s.rsplit("@", 1)
        hp, cred = (_host_port(right), left) if _host_port(right) else (_host_port(left), right)
        if not hp:
            return None
        user, _, pw = cred.partition(":")
        host, port = hp
    else:
        parts = s.split(":")
        if len(parts) == 2 and _host_port(s):
            host, port = _host_port(s)
        elif len(parts) >= 4 and _HOST.match(parts[0]) and _port(parts[1]):          # host:port:user:pass
            host, port, user, pw = parts[0], _port(parts[1]), parts[2], ":".join(parts[3:])
        elif len(parts) >= 4 and _port(parts[-1]) and _HOST.match(parts[-2]):        # user:pass:host:port
            host, port, user, pw = parts[-2], _port(parts[-1]), parts[0], ":".join(parts[1:-2])
        else:
            return None
    return {"kind": kind, "host": host, "port": port, "username": user[:120], "password": pw[:120]}


def parse_many(text, default_kind="socks5"):
    """Every readable line of a pasted list, without repeats. Returns (proxies, number_of_lines_that_could_not_be_read)."""
    seen, out, bad = set(), [], 0
    for line in (text or "").splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        p = parse_line(line, default_kind)
        if not p:
            bad += 1
            continue
        key = (p["kind"], p["host"].lower(), p["port"], p["username"])
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out, bad


def to_dict(p):
    """What the app receives for one proxy."""
    return {"id": p.id, "type": p.kind, "host": p.host, "port": p.port, "user": p.username or "", "pass": p.password or "",
            "name": p.name or "", "country": (p.country_code or "").upper(), "note": p.note or ""}


def public_list():
    rows = FreeProxy.query.filter_by(is_active=True).order_by(FreeProxy.id.desc()).limit(MAX_LIST).all()
    return {"proxies": [to_dict(p) for p in rows]}
