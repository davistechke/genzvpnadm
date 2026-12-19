import base64
import json

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from services import push


def _account():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return key, {"private_key": pem, "client_email": "x@y.iam.gserviceaccount.com", "project_id": "demo"}


def test_not_configured_does_nothing(monkeypatch):
    monkeypatch.delenv("FCM_SERVICE_ACCOUNT", raising=False)
    monkeypatch.delenv("FCM_SERVICE_ACCOUNT_FILE", raising=False)
    monkeypatch.setattr(push, "BUILTIN", None)
    assert not push.configured()
    assert push.send("notice", 1, "Hi", "there") is False
    push.notify("notice", 1, "Hi", "there")   # must not raise


def test_jwt_is_signed_so_google_accepts_it():
    key, info = _account()
    jwt = push._signed_jwt(info, now=1000)
    head, claims, sig = jwt.split(".")
    pad = lambda t: t + "=" * (-len(t) % 4)
    assert json.loads(base64.urlsafe_b64decode(pad(head)))["alg"] == "RS256"
    c = json.loads(base64.urlsafe_b64decode(pad(claims)))
    assert c["iss"] == info["client_email"] and c["scope"] == push.SCOPE and c["exp"] == 4600
    key.public_key().verify(base64.urlsafe_b64decode(pad(sig)), (head + "." + claims).encode(),
                            padding.PKCS1v15(), hashes.SHA256())


def test_message_is_data_only_high_priority_to_everyone():
    m = push.build_message("notice", 7, "T" * 200, "body")["message"]
    assert m["topic"] == "all" and "notification" not in m
    assert m["android"]["priority"] == "HIGH"
    assert m["data"]["kind"] == "notice" and m["data"]["id"] == "7" and len(m["data"]["title"]) == 80


def test_send_posts_to_fcm(monkeypatch):
    _, info = _account()
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT", json.dumps(info))
    seen = {}

    class R:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"access_token": "tok", "expires_in": 3600}'

    def fake(req, timeout=0):
        seen.setdefault("urls", []).append(req.full_url)
        seen["auth"] = req.headers.get("Authorization")
        return R()

    monkeypatch.setattr(push.urllib.request, "urlopen", fake)
    push._token.update(value="", expires=0.0)
    assert push.send("ad", 3, "Sale", "Today") is True
    assert seen["urls"][-1] == "https://fcm.googleapis.com/v1/projects/demo/messages:send"
    assert seen["auth"] == "Bearer tok"


def test_built_in_key_is_used_when_no_environment_setting(monkeypatch):
    monkeypatch.delenv("FCM_SERVICE_ACCOUNT", raising=False)
    monkeypatch.delenv("FCM_SERVICE_ACCOUNT_FILE", raising=False)
    assert push.BUILTIN is not None and push.configured()
    assert push._account()["project_id"] == "genzvpn"
    assert push._signed_jwt(push._account()).count(".") == 2   # the built-in key really signs


def test_admin_message_tells_the_truth_about_what_google_answered():
    from services.push import result_message
    assert result_message("Sent.", (True, ""))[1] == "ok" and "accepted" in result_message("Sent.", (True, ""))[0]
    text, cat = result_message("Sent.", (False, "HTTP 403 API disabled"))
    assert cat == "error" and "HTTP 403 API disabled" in text
    assert result_message("Sent.", None)[1] == "ok"
