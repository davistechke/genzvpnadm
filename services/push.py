"""Real push notifications through Firebase Cloud Messaging (FCM).

Why: a phone that has closed GenzVPN (or whose maker's battery saver killed it) cannot keep its own connection open.
Google's push channel is the one thing such phones keep alive for every app, so a message sent through it wakes
GenzVPN, which then downloads the new notification and shows it as a normal Android notification with sound.

How: every phone subscribes to the FCM topic "all". When the admin posts a notification or an ad, this sends ONE
data-only, high-priority message to that topic (no tokens are stored on the server). The app reacts to the message by
fetching the config and showing whatever is new (see GenzFcmService in the Android app).

The service-account key lives in services/fcm_account.py (built into the code). The FCM_SERVICE_ACCOUNT environment
variable, or FCM_SERVICE_ACCOUNT_FILE (a path), take priority over it when set, which makes it easy to swap keys.
Without any key everything keeps working and this does nothing.
"""
import base64
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

try:
    from services.fcm_account import INFO as BUILTIN
except Exception:   # the key file is optional
    BUILTIN = None

log = logging.getLogger("genzvpn.push")

TOPIC = "all"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_token = {"value": "", "expires": 0.0}
_lock = threading.Lock()


def _account():
    raw = os.getenv("FCM_SERVICE_ACCOUNT", "").strip()
    path = os.getenv("FCM_SERVICE_ACCOUNT_FILE", "").strip()
    if not raw and path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            raw = f.read()
    if not raw:
        info = BUILTIN
        return info if info and info.get("private_key") and info.get("client_email") and info.get("project_id") else None
    try:
        info = json.loads(raw)
        return info if info.get("private_key") and info.get("client_email") and info.get("project_id") else None
    except ValueError:
        return None


def configured():
    return _account() is not None


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def _signed_jwt(info, now=None):
    now = int(now or time.time())
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64(json.dumps({
        "iss": info["client_email"], "scope": SCOPE,
        "aud": info.get("token_uri", "https://oauth2.googleapis.com/token"),
        "iat": now, "exp": now + 3600,
    }).encode())
    key = serialization.load_pem_private_key(info["private_key"].encode(), password=None)
    sig = key.sign(head + b"." + claims, padding.PKCS1v15(), hashes.SHA256())
    return (head + b"." + claims + b"." + _b64(sig)).decode()


def _access_token(info):
    with _lock:
        if _token["value"] and time.time() < _token["expires"]:
            return _token["value"]
        body = urllib.parse.urlencode({
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": _signed_jwt(info)}).encode()
        req = urllib.request.Request(info.get("token_uri", "https://oauth2.googleapis.com/token"), data=body)
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode())
        _token["value"] = data["access_token"]
        _token["expires"] = time.time() + int(data.get("expires_in", 3600)) - 300
        return _token["value"]


def build_message(kind, ident, title, body):
    """Data-only and high priority: Android hands it to the app even when the app is closed."""
    return {"message": {
        "topic": TOPIC,
        "data": {"kind": kind, "id": str(ident or ""), "title": (title or "")[:80], "body": (body or "")[:300]},
        "android": {"priority": "HIGH", "ttl": "86400s"},
    }}


def send(kind, ident, title, body):
    """Sends one message to every phone. Returns True when Google accepted it. Never raises."""
    info = _account()
    if not info:
        return False
    try:
        payload = json.dumps(build_message(kind, ident, title, body)).encode()
        req = urllib.request.Request(
            f"https://fcm.googleapis.com/v1/projects/{info['project_id']}/messages:send", data=payload,
            headers={"Authorization": "Bearer " + _access_token(info), "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return 200 <= r.status < 300
    except Exception as e:   # push is best effort: the phones still get it through their own live connection
        log.warning("FCM send failed: %s", e)
        return False


def deliver(kind, ident, title, body):
    """Sends now and says what Google answered, so the admin panel can tell the truth instead of always saying "Sent".
    Returns None when push is off (no key, or under tests), else (True, "") or (False, "why Google refused it")."""
    try:
        from flask import current_app
        if current_app.config.get("TESTING"):
            return None
    except Exception:
        pass
    info = _account()
    if not info:
        return None
    try:
        payload = json.dumps(build_message(kind, ident, title, body)).encode()
        req = urllib.request.Request(
            f"https://fcm.googleapis.com/v1/projects/{info['project_id']}/messages:send", data=payload,
            headers={"Authorization": "Bearer " + _access_token(info), "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return (True, "") if 200 <= r.status < 300 else (False, f"HTTP {r.status}")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode()).get("error", {}).get("message", "")
        except Exception:
            pass
        log.warning("FCM send refused: HTTP %s %s", e.code, detail)
        return False, f"HTTP {e.code} {detail}".strip()[:200]
    except Exception as e:
        log.warning("FCM send failed: %s", e)
        return False, f"{type(e).__name__}: {e}"[:200]


def result_message(what, res):
    """The sentence the admin sees after posting. (text, category)"""
    if res is None:
        return (f"{what} Phones with the app running get it right away; set up Firebase push (see FIREBASE_SETUP.md) so closed apps get it too.", "ok")
    if res[0]:
        return (f"{what} Google accepted the push: phones get it within seconds as a notification, even with the app closed.", "ok")
    return (f"{what} But Google refused the push ({res[1]}), so closed apps will only get it when they next check (about every 15 minutes). "
            "If it says the API is disabled, enable the Firebase Cloud Messaging API for the project (see FIREBASE_SETUP.md).", "error")


def notify(kind, ident, title, body):
    """Fire and forget, so the admin's page does not wait for Google."""
    try:
        from flask import current_app
        if current_app.config.get("TESTING"):   # tests must never send real notifications
            return
    except Exception:
        pass
    if configured():
        threading.Thread(target=send, args=(kind, ident, title, body), daemon=True).start()
