"""Hostile input and what every answer carries: forged tokens, injection text, a crash, the browser
security headers, and the routing service's budget."""
import base64
import json

import jwt as pyjwt
import pytest

from app.services import routing
from app.utils import pages
from app.utils.security_headers import content_security_policy


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


# ---------- Tokens ----------


@pytest.mark.filterwarnings("ignore:The HMAC key is")  # the short key is the point of the forged token
def test_forged_and_tampered_tokens_are_refused(app, client, auth, data):
    good = auth("boss@acme.test")["Authorization"].split()[1]
    assert client.get("/api/users/me", headers=bearer(good)).status_code == 200
    payload = pyjwt.decode(good, options={"verify_signature": False})
    secret = app.config["JWT_SECRET_KEY"]
    head, body, signature = good.split(".")
    elevated = dict(payload, sub="999999")
    forged = {
        "payload changed, signature kept": f"{head}.{b64(json.dumps(elevated).encode())}.{signature}",
        "signed with another secret": pyjwt.encode(payload, "another-secret-of-the-right-length-0123456789", algorithm="HS256"),
        "no signature (alg none)": f"{b64(json.dumps({'alg': 'none', 'typ': 'JWT'}).encode())}.{body}.",
        "another algorithm, the right secret": pyjwt.encode(payload, secret, algorithm="HS512"),
        "not a token": "not.a.token",
        "empty": "",
    }
    for name, token in forged.items():
        response = client.get("/api/users/me", headers=bearer(token))
        assert response.status_code in (401, 422), name
        assert "user" not in (response.get_json(silent=True) or {}), name


# ---------- Text that looks like an attack ----------


def test_injection_text_is_only_ever_text(client, auth, data):
    headers = auth("boss@acme.test")
    before = client.get("/api/jobs", headers=headers).get_json()["jobs"]
    assert before
    for evil in ("' OR '1'='1", "'; DROP TABLE job; --", '" OR 1=1 --', "%", "_", "\\", "1 UNION SELECT password_hash FROM user", "x" * 5000):
        response = client.get("/api/jobs", headers=headers, query_string={"q": evil})
        assert response.status_code == 200, evil
        # Nothing is titled like that, and "%" or a quote doesn't mean "everything".
        assert response.get_json()["jobs"] == [], evil
        login = client.post("/api/auth/login", json={"email": evil, "password": evil})
        assert login.status_code in (400, 401), evil
    # The table is still there, and the same.
    assert client.get("/api/jobs", headers=headers).get_json()["jobs"] == before


def test_an_unexpected_error_is_answered_without_details(app, client):
    @app.get("/api/_boom")
    def boom():
        raise RuntimeError("the database password is hunter2")

    response = client.get("/api/_boom")
    assert response.status_code == 500
    text = response.get_data(as_text=True)
    assert "hunter2" not in text and "Traceback" not in text and "RuntimeError" not in text
    assert response.get_json()["error"]


# ---------- Headers ----------


def test_pages_carry_a_content_security_policy_and_every_answer_the_other_headers(app, client):
    @app.get("/__page")
    def page():
        return "<!doctype html><title>x</title>", 200, {"Content-Type": "text/html; charset=utf-8"}

    policy = client.get("/__page").headers["Content-Security-Policy"]
    for needed in ("default-src 'self'", "script-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'"):
        assert needed in policy
    script_rule = [part for part in policy.split(";") if part.strip().startswith("script-src")][0]
    assert "unsafe" not in script_rule and "http" not in script_rule

    answer = client.get("/api/health")
    for name in ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy"):
        assert name in answer.headers, name
    assert "microphone=()" in answer.headers["Permissions-Policy"] and "geolocation=(self)" in answer.headers["Permissions-Policy"]
    # Data answers aren't pages, and a policy on a PDF stops some browsers' viewers.
    assert "Content-Security-Policy" not in answer.headers


def test_files_in_a_bucket_add_its_address_to_what_the_page_may_connect_to():
    assert "connect-src 'self' https://tiles.openfreemap.org;" in content_security_policy({"STORAGE_BACKEND": "local"})
    r2 = content_security_policy({"STORAGE_BACKEND": "s3", "S3_ENDPOINT_URL": "https://abc123.r2.cloudflarestorage.com"})
    assert "connect-src 'self' https://tiles.openfreemap.org https://abc123.r2.cloudflarestorage.com https://*.abc123.r2.cloudflarestorage.com;" in r2
    assert "https://*.amazonaws.com" in content_security_policy({"STORAGE_BACKEND": "s3", "S3_ENDPOINT_URL": ""})


# ---------- The routing service's budget ----------


@pytest.fixture
def asked(app, monkeypatch):
    """The routing service, counting how often it is asked."""
    app.config.update(ROUTING_API_KEY="a-key", ROUTING_PROVIDER="openrouteservice", RATELIMIT_ENABLED=True)
    calls = []

    def fake_matrix(self, points):
        calls.append(len(points))
        return routing.StraightLine(25).matrix(points)

    monkeypatch.setattr(routing.OpenRouteService, "matrix", fake_matrix)
    return calls


def points(count):
    return [(-1.29 + i / 1000, 36.79) for i in range(count)]


def test_each_company_and_the_site_have_a_routing_budget(app, asked):
    app.config.update(ROUTING_COMPANY_LIMIT="2 per hour", ROUTING_SITE_LIMIT="3 per hour")
    for _ in range(2):
        assert routing.drive_matrix(points(3), 101)[2] == "openrouteservice"
    # Company 101's two are spent: its next plan is a straight-line estimate, and the service isn't asked.
    assert routing.drive_matrix(points(3), 101)[2] == routing.StraightLine.name and len(asked) == 2
    # Another company has its own budget, until the whole site's is spent.
    assert routing.drive_matrix(points(3), 102)[2] == "openrouteservice" and len(asked) == 3
    assert routing.drive_matrix(points(3), 102)[2] == routing.StraightLine.name and len(asked) == 3


def test_a_long_list_of_stops_never_goes_to_the_routing_service(app, asked):
    app.config.update(ROUTING_COMPANY_LIMIT="100 per hour", ROUTING_SITE_LIMIT="100 per hour")
    assert routing.drive_matrix(points(routing.MAX_ROUTED_POINTS + 1), 101)[2] == routing.StraightLine.name
    assert asked == []
    assert routing.drive_matrix(points(routing.MAX_ROUTED_POINTS), 101)[2] == "openrouteservice"


# ---------- Lists ----------


def test_a_list_asked_for_without_a_page_is_still_capped(client, auth, data, monkeypatch):
    headers = auth("boss@acme.test")
    for title in ("One more", "And another"):
        assert client.post("/api/jobs", headers=headers, json={"title": title, "description": "x"}).status_code == 201
    everything = client.get("/api/jobs", headers=headers).get_json()["jobs"]
    assert len(everything) >= 3
    monkeypatch.setattr(pages, "MAX_UNPAGED", 2)
    assert len(client.get("/api/jobs", headers=headers).get_json()["jobs"]) == 2
    # Asking by page still reaches every row.
    paged = client.get("/api/jobs", headers=headers, query_string={"page": 1, "per_page": 50}).get_json()
    assert len(paged["jobs"]) == len(everything) and paged["total"] == len(everything)


def test_a_request_body_over_the_ceiling_is_refused(app, client):
    assert app.config["MAX_CONTENT_LENGTH"] >= 12 * 1024 * 1024  # the biggest file plus a little
    app.config["MAX_CONTENT_LENGTH"] = 2000
    response = client.post("/api/auth/login", json={"email": "a@b.test", "password": "x" * 5000})
    assert response.status_code == 413
    assert "Traceback" not in response.get_data(as_text=True)


@pytest.mark.parametrize(
    "method, url, body, who, setting",
    [
        ("post", "/api/jobs/{job}/files", {"kind": "before", "content_type": "image/jpeg", "size": 10}, "mech@acme.test", "UPLOAD_RATE_LIMIT"),
        ("post", "/api/machines/{machine}/documents", {"content_type": "application/pdf", "size": 10, "name": "x.pdf"}, "boss@acme.test", "UPLOAD_RATE_LIMIT"),
        ("put", "/api/company/logo", {"logo": "x"}, "boss@acme.test", "UPLOAD_RATE_LIMIT"),
        ("get", "/api/jobs/{job}/report.pdf", None, "boss@acme.test", "PDF_RATE_LIMIT"),
        ("get", "/api/insights/export.pdf", None, "boss@acme.test", "PDF_RATE_LIMIT"),
        ("post", "/api/messages/{customer}", {"body": "hi"}, "boss@acme.test", "MESSAGE_RATE_LIMIT"),
        ("post", "/api/customers/requests", {"subject": "x"}, "cust@acme.test", "REQUEST_RATE_LIMIT"),
        ("post", "/api/customers/invite", {"email": "new@x.test", "role": "customer"}, "boss@acme.test", "INVITE_RATE_LIMIT"),
    ],
)
def test_costly_routes_are_capped_per_person(app, client, auth, data, method, url, body, who, setting):
    """Whatever else happens to the first request, the second within the limit is refused with 429."""
    app.config.update(RATELIMIT_ENABLED=True, **{setting: "1 per minute"})
    url = url.format(job=data["job"], machine=data["machine"], customer=data["acme_customer"])
    headers = auth(who)
    first = getattr(client, method)(url, json=body, headers=headers)
    assert first.status_code != 429
    assert getattr(client, method)(url, json=body, headers=headers).status_code == 429
    # Another person has their own allowance.
    other = auth("boss2@acme.test" if who.startswith("boss") else who)
    if other is not headers and who.startswith("boss"):
        assert getattr(client, method)(url, json=body, headers=other).status_code != 429


def test_large_json_answers_are_gzipped_and_sign_in_answers_are_not(client, auth, data):
    import gzip as gz

    from app import db
    from app.models.customer import Customer
    from tests.conftest import PASSWORD

    db.session.add_all(Customer(name=f"Customer {i}", email=f"c{i}@acme.test", company_id=data["acme"]) for i in range(40))
    db.session.commit()
    plain = client.get("/api/customers", headers=auth("boss@acme.test"))
    packed = client.get("/api/customers", headers={**auth("boss@acme.test"), "Accept-Encoding": "gzip, br"})
    assert "Content-Encoding" not in plain.headers
    assert packed.headers["Content-Encoding"] == "gzip" and packed.headers["Vary"] == "Accept-Encoding"
    assert gz.decompress(packed.data) == plain.data and len(packed.data) < len(plain.data) / 3
    signed = client.post("/api/auth/login", json={"email": "boss@acme.test", "password": PASSWORD}, headers={"Accept-Encoding": "gzip"})
    assert signed.status_code == 200 and "Content-Encoding" not in signed.headers
