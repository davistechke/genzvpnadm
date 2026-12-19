import gzip
import json
import ipaddress
import re
from datetime import timedelta

from flask import Blueprint, Response, current_app, request

from models import (OWN_PROXY_ID, OWN_TWEAK_ID, PhoneInfo, Presence, TweakAttempt, PhoneSeen, PresenceUsage, Tweak, UsageDay, UsageSession,
                   current_rev, db, get_setting, set_setting, utcnow)
from routes.common import record_failure, throttled
from services.bundle import body_and_etag, build_bundle
from services.lock import lock
from services.phones import clean_info
from services.proxies import public_list as free_proxy_list

bp = Blueprint("api", __name__, url_prefix="/api/v1")


@bp.get("/config")
def config():
    """Public, no login. Small on purpose: ETag + gzip so it costs users almost no data."""
    body, etag = body_and_etag(build_bundle(public=True))
    headers = {"ETag": etag, "Cache-Control": "no-cache", "Content-Type": "application/json; charset=utf-8",
               "Access-Control-Allow-Origin": "*"}
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304, headers={"ETag": etag})
    key = current_app.config["CONFIG_KEY"]
    if key:  # the ETag was computed on the plain text, so caching still works with a fresh random nonce
        body = lock(body, key)
    if "gzip" in request.headers.get("Accept-Encoding", "") and len(body) > 400:
        body = gzip.compress(body, 6)
        headers["Content-Encoding"] = "gzip"
    return Response(body, headers=headers)


@bp.get("/proxies")
def proxies():
    """The free proxies the admin posted. Public like /config: ETag + gzip, and locked with the same key when one is set."""
    body, etag = body_and_etag(free_proxy_list())
    headers = {"ETag": etag, "Cache-Control": "no-cache", "Content-Type": "application/json; charset=utf-8",
               "Access-Control-Allow-Origin": "*"}
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304, headers={"ETag": etag})
    key = current_app.config["CONFIG_KEY"]
    if key:
        body = lock(body, key)
    if "gzip" in request.headers.get("Accept-Encoding", "") and len(body) > 400:
        body = gzip.compress(body, 6)
        headers["Content-Encoding"] = "gzip"
    return Response(body, headers=headers)


@bp.get("/rev")
def rev():
    """Tells a phone whether the panel changed. `since` is the revision the phone already has; if it is still current the
    answer is held back (when LONGPOLL_SECONDS is set) until something is posted, so an ad or notice arrives within a second."""
    import time
    try:
        since = int(request.args.get("since", "-1"))
    except ValueError:
        since = -1
    end = time.monotonic() + min(current_app.config["LONGPOLL_SECONDS"], 28)
    now_rev = current_rev()
    while now_rev == since and time.monotonic() < end:
        time.sleep(1)
        now_rev = current_rev()
    return Response(json.dumps({"rev": now_rev}), headers={"Content-Type": "application/json", "Cache-Control": "no-store",
                                                          "Access-Control-Allow-Origin": "*"})


def _bytes(value):
    """A byte counter from the app: a whole number, never negative, capped so a bad value cannot wreck the totals."""
    try:
        return max(0, min(int(value), 10**13))
    except (TypeError, ValueError):
        return 0


def _record_usage(device, down, up, sid=""):
    """Add what this phone moved since its last report to its day total and the all-time totals, and remember its
    session figures for the Online tab. The app sends running totals for a VPN session together with the session id:
    only the difference from what was last accepted for that same session is added, so nothing is counted twice. A new
    session id (or a counter that went backwards) starts again from zero. Older apps send no id; they are treated as
    one long session and a counter that went backwards starts it again."""
    sid = re.sub(r"[^0-9a-zA-Z\-]", "", str(sid or ""))[:64]
    now = utcnow()
    sess = db.session.get(UsageSession, device)
    if sess is None:
        sess = UsageSession(device=device, sid=sid, down=0, up=0)
        db.session.add(sess)
    if sess.sid != sid:
        sess.sid, sess.down, sess.up = sid, 0, 0
    add_down = down - sess.down if down >= sess.down else down
    add_up = up - sess.up if up >= sess.up else up
    sess.down, sess.up, sess.updated_at = down, up, now
    if add_down or add_up:
        set_setting("usage_down_total", str(_bytes(get_setting("usage_down_total", "0")) + add_down))
        set_setting("usage_up_total", str(_bytes(get_setting("usage_up_total", "0")) + add_up))
        day = (now + timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])).date()
        row = db.session.get(UsageDay, (device, day))
        if row is None:
            row = UsageDay(device=device, day=day, down=0, up=0)
            db.session.add(row)
        row.down, row.up = (row.down or 0) + add_down, (row.up or 0) + add_up
    # what the Online tab shows for this phone: its running figures for the current session
    shown = db.session.get(PresenceUsage, device)
    if shown is None:
        shown = PresenceUsage(device=device, down=0, up=0)
        db.session.add(shown)
    shown.down, shown.up = down, up


def _purge_usage():
    """At most once an hour: drop session records of phones silent for 3 days and day totals older than USAGE_KEEP_DAYS."""
    if throttled("usage:purge", limit=1, window=3600) is False:
        record_failure("usage:purge")
        now = utcnow()
        UsageSession.query.filter(UsageSession.updated_at < now - timedelta(days=3)).delete()
        keep = (now + timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])).date() - timedelta(days=current_app.config["USAGE_KEEP_DAYS"])
        UsageDay.query.filter(UsageDay.day < keep).delete()


def _ip_or_blank(text):
    try:
        return str(ipaddress.ip_address(str(text).strip()))
    except ValueError:
        return ""


OWN_KINDS = {"ssh": "SSH", "v2ray": "V2Ray", "custom": "Custom"}
# Fields kept from a connected own-tweak's "own_detail", by kind (Davis asked for full details on connected own-tweaks
# to be forwarded to the admin panel; a failed attempt still records only a count and the device, see /attempt below).
OWN_DETAIL_FIELDS = {
    "ssh": ("host", "port", "ssh_user", "ssh_pass", "ssh_proxy", "ssh_sni", "ssh_payload"),
    "v2ray": ("v2_link", "v2_proto", "v2_uuid", "host", "port", "v2_network", "v2_tls", "v2_hosthdr", "v2_path", "v2_sni"),
    "custom": ("custom_json",),
}


def _own_detail(kind, raw):
    """The user's own-tweak form, trimmed to the fields for its kind and bounded in size, as JSON for display."""
    if not isinstance(raw, dict):
        return ""
    out = {}
    for key in OWN_DETAIL_FIELDS.get(kind, ()):
        value = raw.get(key)
        if value in (None, ""):
            continue
        out[key] = str(value)[:2000]
    try:
        text = json.dumps(out, separators=(",", ":"))
    except (TypeError, ValueError):
        return ""
    return text[:4000]


@bp.post("/presence")
def presence():
    """The app calls this every 30 seconds while the VPN is connected, and once more with state "off" when it disconnects.
    It tells the panel that this phone is online, on which tweak, the address websites see, and the kind of
    phone it is (optional "manufacturer", "model", "android" and "sdk"). Nothing about what the user does online is sent."""
    ip = request.remote_addr or ""
    data = request.get_json(silent=True) or {}
    device = str(data.get("device", ""))
    if not re.fullmatch(r"[0-9a-f-]{16,64}", device):
        current_app.logger.warning("presence: rejected a report with a bad device id from %s", ip)
        return Response(status=400)
    # Reports arrive through the VPN, so many phones share one address (the VPN server's). Limit per phone, with a
    # generous limit per address on top to stop flooding.
    for key, limit in ((f"presence:dev:{device}", 12), (f"presence:ip:{ip}", current_app.config["PRESENCE_IP_LIMIT"])):
        if throttled(key, limit=limit, window=60):
            current_app.logger.warning("presence: too many reports from %s (%s)", device[:6], ip)
            return Response(status=429)
        record_failure(key)  # counts every call, not only failures
    now = utcnow()
    Presence.query.filter(Presence.last_seen < now - timedelta(seconds=current_app.config["PRESENCE_KEEP_SECONDS"])).delete()
    # Presence rows were just purged above; drop usage rows whose phone is gone too.
    PresenceUsage.query.filter(~PresenceUsage.device.in_(db.session.query(Presence.device))).delete(synchronize_session=False)
    down, up = _bytes(data.get("down")), _bytes(data.get("up"))
    sid = data.get("sid", "")
    _purge_usage()
    if data.get("state") == "off":
        if down or up:
            _record_usage(device, down, up, sid)   # the last figures of the session
        Presence.query.filter_by(device=device).delete()
        PresenceUsage.query.filter_by(device=device).delete()
        UsageSession.query.filter_by(device=device).delete()   # the session is over; the next one starts from zero
        db.session.commit()
        return Response(status=204)
    try:
        tweak_id = int(data.get("tweak"))
    except (TypeError, ValueError):
        tweak_id = None
    tweak = db.session.get(Tweak, tweak_id) if tweak_id else None
    row = db.session.get(Presence, device)
    fresh = row is None or row.tweak_id != tweak_id or \
        (now - row.last_seen).total_seconds() > current_app.config["ONLINE_SECONDS"] * 2
    if row is None:
        row = Presence(device=device)
        db.session.add(row)
    if fresh:
        row.connected_at = now
    # A phone connected through its owner's own proxy (id -3) is counted online like any other; nothing about the proxy is sent.
    # A phone connected with a tweak the user made themselves (id -4): the name they gave it, and its full details, are
    # forwarded here while it stays connected (reported again every 30s); a failed attempt never reaches this far, see /attempt.
    own_detail = ""
    if tweak_id == OWN_TWEAK_ID:
        kind = str(data.get("own_kind", "")).lower()
        user_name = re.sub(r"[\r\n\t]+", " ", str(data.get("own_name", ""))).strip()[:60] or "Unnamed"
        own_name = f"Own tweak ({OWN_KINDS.get(kind, 'other')}) \u2014 {user_name}"
        own_detail = _own_detail(kind, data.get("own_detail"))
    row.tweak_id = tweak_id
    row.tweak_name = ("My own proxy" if tweak_id == OWN_PROXY_ID else own_name if tweak_id == OWN_TWEAK_ID
                      else (tweak.name if tweak else ""))[:80]
    row.own_detail = own_detail
    # The phone's own address as the app reports it (its public address from before connecting, or its carrier-network
    # address). The request itself comes through the VPN, so the address the server sees is the VPN's, not the phone's.
    row.ip, row.exit_ip = (_ip_or_blank(data.get("phone_ip", "")) or ip)[:64], _ip_or_blank(data.get("exit_ip", ""))
    row.app_version, row.last_seen = str(data.get("app", ""))[:20], now
    seen = db.session.get(PhoneSeen, device)   # remember this phone connected (once per phone, for the Stats tab)
    if seen is None:
        db.session.add(PhoneSeen(device=device, first_connected=now, last_connected=now))
    else:
        seen.last_connected = now
    info = clean_info(data, request.headers.get("User-Agent", ""))
    if info:                                  # model and Android version, for the Online and Stats tabs
        pi = db.session.get(PhoneInfo, device)
        if pi is None:
            pi = PhoneInfo(device=device)
            db.session.add(pi)
        for k, v in info.items():
            setattr(pi, k, v)
        pi.updated_at = now
    _record_usage(device, down, up, sid)
    db.session.commit()
    return Response(status=204)



@bp.post("/attempt")
def attempt():
    """The app calls this once after every connection attempt: which tweak, whether it worked, how long it took and, when
    it failed, a short reason (e.g. "timeout", "auth failed"). It feeds the panel's Health tab. Nothing about what the
    user does online is sent."""
    ip = request.remote_addr or ""
    data = request.get_json(silent=True) or {}
    device = str(data.get("device", ""))
    if not re.fullmatch(r"[0-9a-f-]{16,64}", device):
        return Response(status=400)
    for key, limit in ((f"attempt:dev:{device}", 30), (f"attempt:ip:{ip}", current_app.config["PRESENCE_IP_LIMIT"])):
        if throttled(key, limit=limit, window=60):
            return Response(status=429)
        record_failure(key)
    try:
        tweak_id = int(data.get("tweak"))
    except (TypeError, ValueError):
        tweak_id = None
    # A tweak the user made themselves: still counted (so failed-attempt totals and device counts are accurate), but
    # never with its host, login or config -- only the kind (SSH, V2Ray...) goes into its name here.
    if tweak_id == OWN_TWEAK_ID:
        row_tweak_id, row_tweak_name = OWN_TWEAK_ID, "Own tweak (" + OWN_KINDS.get(str(data.get("own_kind", "")).lower(), "other") + ")"
    else:
        tweak = db.session.get(Tweak, tweak_id) if tweak_id else None
        if tweak is None:
            return Response(status=204)          # a tweak that no longer exists tells us nothing useful
        row_tweak_id, row_tweak_name = tweak.id, tweak.name[:80]
    try:
        ms = max(0, min(int(data.get("ms")), 600_000))
    except (TypeError, ValueError):
        ms = 0
    ok = data.get("ok") is True
    reason = "" if ok else re.sub(r"[^\w .:/\-]", "", str(data.get("reason") or ""))[:60].strip().lower() or "unknown"
    try:        # a report the phone kept until it could get through says how old it is
        age = max(0, min(int(data.get("age")), 7 * 86400))
    except (TypeError, ValueError):
        age = 0
    now = utcnow()
    db.session.add(TweakAttempt(tweak_id=row_tweak_id, tweak_name=row_tweak_name, device=device, ok=ok, ms=ms, reason=reason,
                                created_at=now - timedelta(seconds=age)))
    if throttled("attempt:purge", limit=1, window=3600) is False:       # at most once an hour per worker
        record_failure("attempt:purge")
        TweakAttempt.query.filter(TweakAttempt.created_at < now - timedelta(days=current_app.config["ATTEMPT_KEEP_DAYS"])).delete()
    db.session.commit()
    return Response(status=204)
