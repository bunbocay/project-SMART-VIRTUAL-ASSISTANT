"""G1 Authentication, Authorization & Frontend Foundation tests."""
import re
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3.auth import create_admin, password_hash, token_hash, verify_password
from main import app

STATIC_V3_DIR = Path(__file__).resolve().parents[1] / "static" / "v3"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "v3_g1.db")


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def register_and_login(client, username, role, password="StrongPassword!123", display_name=None):
    reg = client.post(
        "/api/v3/auth/register",
        json={
            "username": username,
            "display_name": display_name or f"User {username}",
            "password": password,
            "role": role,
        },
    )
    assert reg.status_code == 201, reg.text
    login = client.post(
        "/api/v3/auth/login",
        json={"username": username, "password": password},
    )
    assert login.status_code == 200, login.text
    body = login.json()
    return body["access_token"], {"Authorization": f"Bearer {body['access_token']}"}, body["user"]


def test_password_hash_scrypt_and_verify():
    raw = "  Keep Leading And Trailing Spaces 123  "
    h1 = password_hash(raw)
    h2 = password_hash(raw)
    assert h1.startswith("scrypt$")
    assert h1 != h2
    assert raw not in h1
    assert verify_password(raw, h1) is True
    assert verify_password(raw.strip(), h1) is False
    assert verify_password(raw, "invalid-format") is False
    assert verify_password(raw, "sha256$aa$bb") is False


def test_register_two_roles_no_session_and_reject_invalid(client):
    for role, uname in [("DONOR", "donor_01"), ("RECIPIENT", "recipient_01")]:
        res = client.post(
            "/api/v3/auth/register",
            json={
                "username": uname,
                "display_name": "  Nguyễn Văn A  ",
                "password": "valid-password-10",
                "role": role,
            },
        )
        assert res.status_code == 201
        data = res.json()
        assert data["username"] == uname
        assert data["display_name"] == "Nguyễn Văn A"
        assert data["role"] == role
        assert "access_token" not in data
        assert "password" not in data
        assert "password_hash" not in data

    # Reject public ADMIN, short password, whitespace display_name, invalid username, extra fields
    invalid_payloads = [
        {"username": "adm01", "display_name": "Admin", "password": "valid-password-10", "role": "ADMIN"},
        {"username": "u_shortpw", "display_name": "Test", "password": "short9999", "role": "DONOR"},
        {"username": "u_blank", "display_name": "   ", "password": "valid-password-10", "role": "DONOR"},
        {"username": "bad user!", "display_name": "Test", "password": "valid-password-10", "role": "DONOR"},
        {"username": "ab", "display_name": "Test", "password": "valid-password-10", "role": "DONOR"},
        {
            "username": "u_extra",
            "display_name": "Test",
            "password": "valid-password-10",
            "role": "DONOR",
            "confirm_password": "valid-password-10",
        },
    ]
    for payload in invalid_payloads:
        assert client.post("/api/v3/auth/register", json=payload).status_code == 422


def test_duplicate_username_exact_and_case_insensitive(client):
    p = {
        "username": "CaseUser_01",
        "display_name": "Case User",
        "password": "valid-password-10",
        "role": "DONOR",
    }
    assert client.post("/api/v3/auth/register", json=p).status_code == 201
    assert client.post("/api/v3/auth/register", json=p).status_code == 409
    assert (
        client.post(
            "/api/v3/auth/register",
            json={**p, "username": "caseuser_01", "role": "RECIPIENT"},
        ).status_code
        == 409
    )


def test_password_whitespace_preserved_and_wrong_credentials(client):
    pw = "  spaced-password-10  "
    _, headers, _ = register_and_login(client, "space_user", "DONOR", password=pw)
    assert client.get("/api/v3/auth/me", headers=headers).status_code == 200
    assert (
        client.post("/api/v3/auth/login", json={"username": "space_user", "password": pw.strip()}).status_code
        == 401
    )
    assert (
        client.post("/api/v3/auth/login", json={"username": "nonexistent", "password": pw}).status_code
        == 401
    )


def test_session_expiry_deactivation_and_logout_replay(client):
    token1, h1, user = register_and_login(client, "session_user", "DONOR")
    # Login second session to ensure logout only revokes the presented token
    r2 = client.post("/api/v3/auth/login", json={"username": "session_user", "password": "StrongPassword!123"})
    assert r2.status_code == 200
    token2 = r2.json()["access_token"]
    h2 = {"Authorization": f"Bearer {token2}"}

    # Token stored as SHA256 hash, never plaintext
    with db.get_db() as conn:
        hashes = {row["token_hash"] for row in conn.execute("SELECT token_hash FROM sessions").fetchall()}
        assert token1 not in hashes
        assert token_hash(token1) in hashes

    # Logout returns 204 with empty body and blocks replay of token1
    out = client.post("/api/v3/auth/logout", headers=h1)
    assert out.status_code == 204
    assert out.content == b""
    assert client.get("/api/v3/auth/me", headers=h1).status_code == 401
    assert client.get("/api/v3/auth/me", headers=h2).status_code == 200

    # Expired session rejected with 401
    with db.get_db(write=True) as conn:
        conn.execute(
            "UPDATE sessions SET expires_at=? WHERE token_hash=?",
            ("2020-01-01T00:00:00.000000Z", token_hash(token2)),
        )
    assert client.get("/api/v3/auth/me", headers=h2).status_code == 401

    # Deactivated account cannot login or reuse active token
    _, h3, _ = (
        None,
        {
            "Authorization": "Bearer "
            + client.post(
                "/api/v3/auth/login",
                json={"username": "session_user", "password": "StrongPassword!123"},
            ).json()["access_token"]
        },
        None,
    )
    assert client.get("/api/v3/auth/me", headers=h3).status_code == 200
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE users SET active=0 WHERE id=?", (user["id"],))
    assert client.get("/api/v3/auth/me", headers=h3).status_code == 401
    assert (
        client.post("/api/v3/auth/login", json={"username": "session_user", "password": "StrongPassword!123"}).status_code
        == 401
    )

    # Oversized token rejected before DB lookup
    assert client.get("/api/v3/auth/me", headers={"Authorization": "Bearer " + ("a" * 300)}).status_code == 401


def test_admin_cli_creation_and_cross_role_forbidden(client):
    create_admin("admin_cli", "Quản trị F6U", "AdminStrongPass!2026")
    adm_login = client.post(
        "/api/v3/auth/login",
        json={"username": "admin_cli", "password": "AdminStrongPass!2026"},
    )
    assert adm_login.status_code == 200
    assert adm_login.json()["user"]["role"] == "ADMIN"
    h_admin = {"Authorization": f"Bearer {adm_login.json()['access_token']}"}

    _, h_donor, _ = register_and_login(client, "donor_rbac", "DONOR")
    _, h_recip, _ = register_and_login(client, "recip_rbac", "RECIPIENT")

    # Donor blocked from Recipient & Admin endpoints
    for path in ["/api/v3/requests", "/api/v3/tokens", "/api/v3/queue", "/api/v3/inventory", "/api/v3/allocation/snapshot", "/api/v3/admin/reviews/donations"]:
        assert client.get(path, headers=h_donor).status_code == 403, path

    # Recipient blocked from Donor & Admin endpoints
    for path in ["/api/v3/donations", "/api/v3/queue", "/api/v3/inventory", "/api/v3/allocation/snapshot", "/api/v3/admin/reviews/requests"]:
        assert client.get(path, headers=h_recip).status_code == 403, path

    # Admin blocked from Donor/Recipient personal submission endpoints, allowed on Admin snapshot
    for path in ["/api/v3/donations", "/api/v3/requests", "/api/v3/tokens"]:
        assert client.get(path, headers=h_admin).status_code == 403, path
    snap = client.get("/api/v3/allocation/snapshot", headers=h_admin)
    assert snap.status_code == 200
    assert "items" in snap.json() and "requests" in snap.json() and "as_of" in snap.json()


def test_v3_frontend_static_assets_and_safe_dom(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/items/").status_code == 404

    expected_assets = [
        "/static/v3/styles.css",
        "/static/v3/main.js",
        "/static/v3/shared/tokens.css",
        "/static/v3/shared/components.css",
        "/static/v3/shared/dom.js",
        "/static/v3/shared/status.js",
        "/static/v3/shared/api-client.js",
        "/static/v3/shared/auth-state.js",
        "/static/v3/shared/layout.js",
        "/static/v3/shared/role-shells.js",
        "/static/v3/auth/auth-pages.js",
    ]
    for asset in expected_assets:
        res = client.get(asset)
        assert res.status_code == 200, f"Missing static asset: {asset}"

    # Static guard: no unsafe DOM sink (.innerHTML / .outerHTML / .insertAdjacentHTML) in static/v3 JS
    unsafe_pattern = re.compile(r"\.(innerHTML|outerHTML|insertAdjacentHTML)\b")
    for js_file in STATIC_V3_DIR.rglob("*.js"):
        content = js_file.read_text(encoding="utf-8")
        assert not unsafe_pattern.search(content), f"Unsafe DOM sink found in {js_file}"