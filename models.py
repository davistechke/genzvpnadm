import json
import re
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utcnow():
    return datetime.utcnow()


class Admin(db.Model):
    __tablename__ = "admins"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    def set_password(self, raw):
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw):
        return check_password_hash(self.password_hash, raw)


class Tweak(db.Model):
    """One ready-to-connect config. There are no separate servers: the tweak holds everything the app needs.

    `data` holds protocol-specific settings as JSON (SSH: username, password, payload, proxy; others: the outbound).
    The table has its own name so an older database that still has the previous `servers` / `tweaks` tables
    keeps working: those tables are simply left unused.
    """
    __tablename__ = "tweak_configs"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    country_code = db.Column(db.String(2), default="")
    description = db.Column(db.String(200), default="")
    protocol = db.Column(db.String(12), nullable=False)  # ssh | v2ray | wireguard | custom
    host = db.Column(db.String(255), default="")
    port = db.Column(db.Integer, default=0)
    expires_at = db.Column(db.DateTime)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    sort = db.Column(db.Integer, default=0)
    data = db.Column(db.Text, default="{}")
    created_at = db.Column(db.DateTime, default=utcnow)

    @property
    def cfg(self):
        try:
            return json.loads(self.data or "{}")
        except ValueError:
            return {}

    @cfg.setter
    def cfg(self, value):
        self.data = json.dumps(value, separators=(",", ":"))


class Ad(db.Model):
    """An advert the admin posts; the app shows it on its main screen. Image and link are optional."""
    __tablename__ = "ads"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(80), nullable=False)
    message = db.Column(db.Text, default="")
    image_url = db.Column(db.String(500), default="")
    link_url = db.Column(db.String(500), default="")
    button = db.Column(db.String(30), default="")
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class FreeProxy(db.Model):
    """A free proxy the admin posts. Every phone can list these in the app's Proxy screen and use one with a tap.

    These are public on purpose (anyone with the app sees them), so never put a private, paid proxy here.
    """
    __tablename__ = "free_proxies"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(8), nullable=False, default="socks5")   # socks4 | socks5 | http | https
    host = db.Column(db.String(255), nullable=False)
    port = db.Column(db.Integer, nullable=False)
    username = db.Column(db.String(120), default="")
    password = db.Column(db.String(120), default="")
    name = db.Column(db.String(80), default="")
    country_code = db.Column(db.String(2), default="")
    note = db.Column(db.String(200), default="")
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class Notice(db.Model):
    """A message the admin posts; shows up in the app's Notifications screen."""
    __tablename__ = "notices"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(80), nullable=False)
    message = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=utcnow)


class Setting(db.Model):
    __tablename__ = "settings"
    key = db.Column(db.String(40), primary_key=True)
    value = db.Column(db.Text, default="")


def get_setting(key, default=""):
    row = db.session.get(Setting, key)
    return row.value if row else default


def set_setting(key, value):
    row = db.session.get(Setting, key)
    if row:
        row.value = value
    else:
        db.session.add(Setting(key=key, value=value))


_rev_cache = {"value": 0, "read_at": 0.0}


def bump_rev():
    """Every admin change calls this so apps can tell the config changed."""
    set_setting("rev", str(int(get_setting("rev", "0") or 0) + 1))
    _rev_cache["read_at"] = 0.0   # the next reader looks again instead of trusting a copy made before this change


def current_rev(max_age=1.0):
    """The config revision, read from the database at most once per `max_age` seconds per worker, so thousands of phones
    waiting for news cost one tiny query a second instead of one each."""
    import time
    now = time.monotonic()
    if now - _rev_cache["read_at"] >= max_age:
        db.session.remove()                      # drop any copy this request already holds, then look at the real value
        _rev_cache["value"] = int(get_setting("rev", "0") or 0)
        _rev_cache["read_at"] = now
        db.session.remove()                      # and do not keep a database connection busy while the phone waits
    return _rev_cache["value"]


# ---------------------------------------------------------------- the Android app download
CHUNK = 2 * 1024 * 1024   # an APK is stored in the database in pieces of exactly this size (so it survives redeploys)


def slugify(text):
    return re.sub(r"[^a-z0-9.]+", "-", (text or "").lower()).strip("-") or "app"


class ApkRelease(db.Model):
    """One uploaded version of the Android app."""
    __tablename__ = "apk_releases"
    id = db.Column(db.Integer, primary_key=True)
    app_name = db.Column(db.String(60), nullable=False, default="GenzVPN")
    version = db.Column(db.String(30), nullable=False)
    notes = db.Column(db.Text, default="")
    size = db.Column(db.BigInteger, default=0)
    sha256 = db.Column(db.String(64), default="")
    downloads = db.Column(db.Integer, default=0, nullable=False)
    is_published = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    @property
    def filename(self):
        return f"{slugify(self.app_name)}-{slugify(self.version)}.apk"


class ApkChunk(db.Model):
    __tablename__ = "apk_chunks"
    release_id = db.Column(db.Integer, db.ForeignKey("apk_releases.id"), primary_key=True)
    idx = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.LargeBinary, nullable=False)


class ApkDownload(db.Model):
    """One download. The visitor is a salted hash of address and browser, never the address itself."""
    __tablename__ = "apk_downloads"
    id = db.Column(db.Integer, primary_key=True)
    release_id = db.Column(db.Integer, db.ForeignKey("apk_releases.id"), nullable=False, index=True)
    visitor = db.Column(db.String(16), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)


OWN_PROXY_ID = -3   # what the app sends as the tweak when the user connects through a proxy they added themselves
OWN_TWEAK_ID = -4   # ...and when the user connects with a tweak they made themselves in the app


class Presence(db.Model):
    """Who is connected right now. The app reports every 30 seconds while the VPN is on and once when it turns off.
    Rows are removed on disconnect and anything silent for an hour is purged, so nothing builds up as history."""
    __tablename__ = "presence"
    device = db.Column(db.String(64), primary_key=True)      # random id made by the app on first run, not a hardware id
    tweak_id = db.Column(db.Integer)
    tweak_name = db.Column(db.String(80), default="")
    own_detail = db.Column(db.Text, default="")               # a connected own-tweak's host/login/config, as JSON (see OWN_TWEAK_ID)
    ip = db.Column(db.String(64), default="")                # the phone's address, as the server sees it
    exit_ip = db.Column(db.String(64), default="")           # the address websites see through the VPN, as the app reports it
    app_version = db.Column(db.String(20), default="")
    connected_at = db.Column(db.DateTime, default=utcnow)
    last_seen = db.Column(db.DateTime, default=utcnow, index=True)


class PresenceUsage(db.Model):
    """Bytes a connected phone has moved through the tunnel this session, as its app reports them. Kept in its own table so
    existing databases pick it up without a migration. Removed together with the phone's Presence row."""
    __tablename__ = "presence_usage"
    device = db.Column(db.String(64), primary_key=True)
    down = db.Column(db.BigInteger, default=0, nullable=False)
    up = db.Column(db.BigInteger, default=0, nullable=False)


class UsageSession(db.Model):
    """The last figures a phone reported for its current VPN session (the app sends a random session id with its running
    totals). Only what is new since this row is added to the day totals, so a report that arrives twice, late, or after
    the phone was marked offline can never be counted twice. Not removed with the Presence row; old rows are purged."""
    __tablename__ = "usage_sessions"
    device = db.Column(db.String(64), primary_key=True)
    sid = db.Column(db.String(64), default="", nullable=False)
    down = db.Column(db.BigInteger, default=0, nullable=False)
    up = db.Column(db.BigInteger, default=0, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, index=True)


class UsageDay(db.Model):
    """Data one phone moved through the VPN on one day (by the panel's local day, TZ_OFFSET_HOURS), as its app counts it.
    Feeds the admin panel's \"most data today\" list. Just a random app id and two numbers; nothing about what was browsed."""
    __tablename__ = "usage_days"
    device = db.Column(db.String(64), primary_key=True)
    day = db.Column(db.Date, primary_key=True)
    down = db.Column(db.BigInteger, default=0, nullable=False)
    up = db.Column(db.BigInteger, default=0, nullable=False)


class PhoneSeen(db.Model):
    """Every phone that has ever connected, once. The app reports when it connects (the same report that makes it show
    as online), so this answers "how many phones connected today / this week / ever". A random app id, never a number."""
    __tablename__ = "phones_seen"
    device = db.Column(db.String(64), primary_key=True)
    first_connected = db.Column(db.DateTime, default=utcnow)
    last_connected = db.Column(db.DateTime, default=utcnow, index=True)


class PhoneInfo(db.Model):
    """What kind of phone an app install is: maker, model and Android version, as the app reports them (or, for older
    app versions, as read from the request's User-Agent). Its own table so existing databases pick it up without a
    migration. Kept after the phone disconnects so the Stats tab can show which phones and Android versions are used."""
    __tablename__ = "phone_info"
    device = db.Column(db.String(64), primary_key=True)
    manufacturer = db.Column(db.String(40), default="")
    model = db.Column(db.String(60), default="")
    android = db.Column(db.String(12), default="")       # e.g. "13"
    sdk = db.Column(db.Integer, default=0)               # Android API level, e.g. 33
    updated_at = db.Column(db.DateTime, default=utcnow)


class TweakAttempt(db.Model):
    """One connection attempt as the app reports it: which tweak, did it work, how long it took, and a short reason when
    it failed. Nothing about what the user does online. Old rows are purged after ATTEMPT_KEEP_DAYS."""
    __tablename__ = "tweak_attempts"
    id = db.Column(db.Integer, primary_key=True)
    tweak_id = db.Column(db.Integer, index=True)
    tweak_name = db.Column(db.String(80), default="")
    device = db.Column(db.String(64), default="")        # the app's random id, only to count different phones
    ok = db.Column(db.Boolean, nullable=False, default=False)
    ms = db.Column(db.Integer, default=0)                # time from tapping Start to connected (or to giving up)
    reason = db.Column(db.String(60), default="")
    created_at = db.Column(db.DateTime, default=utcnow, index=True)


# ---------------------------------------------------------------- user requests
REQUEST_KINDS = (("feature", "Feature request"), ("report", "Report a tweak that is not working"),
                 ("suggestion", "Suggestion"))
REQUEST_STATUSES = ("new", "seen", "done")


class UserRequest(db.Model):
    """What a visitor sends from the home page: a tweak that stopped working, a feature they want, or any idea."""
    __tablename__ = "user_requests"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(12), nullable=False, default="suggestion")
    subject = db.Column(db.String(80), default="")      # e.g. the tweak name or the app wanted
    message = db.Column(db.Text, nullable=False)
    contact = db.Column(db.String(80), default="")      # optional: phone / WhatsApp / email so the admin can reply
    status = db.Column(db.String(8), nullable=False, default="new", index=True)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)
