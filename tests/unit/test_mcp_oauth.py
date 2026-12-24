"""An MCP client signing in by itself: protected resource metadata, and the
access tokens the sign-in provider issues for the studio."""

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import OctKey, RSAKey
from tests.fixtures.build_repo_fixture import REPO
from tests.unit.fake_idp import ISSUER, FakeIdP

from munki_web_studio.app import create_app
from munki_web_studio.auth.config import AuthConfigError, parse_auth
from munki_web_studio.repository.config import Repository, Settings

AUDIENCE = "api://studio"
TABLE: dict[str, Any] = {
    "mode": "oidc",
    "issuer": ISSUER,
    "client_id": "studio",
    "public_url": "http://localhost",
    "roles": {"Viewer": ["viewers"], "Editor": ["editors"]},
    "mcp_audience": AUDIENCE,
    "mcp_scope": "api://studio/mcp",
}
METADATA = "/.well-known/oauth-protected-resource/mcp"
HEADERS = {"Accept": "application/json, text/event-stream"}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test-client", "version": "1"},
    },
}


@pytest.fixture
def idp() -> FakeIdP:
    return FakeIdP()


def serve(tmp_path: Path, idp: FakeIdP, table: dict[str, Any]) -> Iterator[TestClient]:
    settings = Settings(
        repositories=(Repository(id="fixture", name="Fixture", root=REPO.resolve()),),
        state_dir=tmp_path / "state",
        rescan_seconds=0,
        auth=parse_auth(table),
    )
    app = create_app(settings, static_dir=tmp_path / "none", oidc_http=idp.http())
    with TestClient(app, base_url="http://localhost", follow_redirects=False) as client:
        yield client


@pytest.fixture
def client(tmp_path: Path, idp: FakeIdP) -> Iterator[TestClient]:
    yield from serve(tmp_path, idp, TABLE)


def claims(**changed: Any) -> dict[str, Any]:
    now = int(time.time())
    found: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "person-1",
        "name": "Example Editor",
        "iat": now,
        "exp": now + 300,
        "scp": "mcp",
        "roles": ["editors"],
    } | changed
    return {k: v for k, v in found.items() if v is not None}


def token(idp: FakeIdP, **changed: Any) -> str:
    return jwt.encode({"alg": "RS256", "kid": "test-key"}, claims(**changed), idp.key)


def initialize(client: TestClient, bearer: str) -> Any:
    return client.post(
        "/mcp", json=INITIALIZE, headers=HEADERS | {"Authorization": f"Bearer {bearer}"}
    )


def test_a_client_is_told_where_to_sign_in(client: TestClient) -> None:
    refused = client.post("/mcp", json=INITIALIZE, headers=HEADERS)
    assert refused.status_code == 401
    challenge = refused.headers["www-authenticate"]
    assert f'resource_metadata="http://localhost{METADATA}"' in challenge
    assert 'scope="api://studio/mcp"' in challenge
    found = client.get(METADATA).json()
    assert found["resource"] == "http://localhost/mcp"
    assert found["authorization_servers"] == [ISSUER]
    assert found["scopes_supported"] == ["api://studio/mcp"]


def test_a_provider_access_token_signs_in_with_its_role(client: TestClient, idp: FakeIdP) -> None:
    bearer = token(idp)
    started = initialize(client, bearer)
    assert started.status_code == 200, started.text
    session = HEADERS | {
        "Authorization": f"Bearer {bearer}",
        "Mcp-Session-Id": started.headers["mcp-session-id"],
    }
    client.post(
        "/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=session
    )
    listed = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "list_changes", "arguments": {}},
        },
        headers=session,
    )
    data = next(line for line in listed.text.splitlines() if line.startswith("data: "))
    assert json.loads(data[6:])["result"]["isError"] is False
    log = client.app.state.audit.entries()  # type: ignore[attr-defined]
    assert [(e.actor, e.interface, e.action, e.outcome) for e in log] == [
        ("person-1", "mcp", "token", "ok")
    ]


def test_a_provider_token_does_not_open_the_web_api(client: TestClient, idp: FakeIdP) -> None:
    headers = {"Authorization": f"Bearer {token(idp)}"}
    assert client.get("/api/repositories", headers=headers).status_code == 401
    assert client.get("/api/session", headers=headers).status_code == 401


@pytest.mark.parametrize(
    "changed",
    [
        {"aud": "someone-else"},
        {"aud": "studio"},
        {"iss": "https://elsewhere.test"},
        {"exp": int(time.time()) - 60},
        {"exp": None},
        {"nbf": int(time.time()) + 600},
        {"sub": None},
        # An ID token, or a token for an application with no person behind it.
        {"scp": None},
        {"scp": "other"},
    ],
)
def test_other_tokens_are_refused(
    client: TestClient, idp: FakeIdP, changed: dict[str, Any]
) -> None:
    assert initialize(client, token(idp, **changed)).status_code == 401


def test_forged_tokens_are_refused(client: TestClient) -> None:
    header = {"alg": "RS256", "kid": "test-key"}
    stranger = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
    other = jwt.encode(header, claims(), stranger)
    secret = OctKey.generate_key(256)
    shared = jwt.encode({"alg": "HS256", "kid": "test-key"}, claims(), secret, algorithms=["HS256"])
    unsigned = shared.rsplit(".", 1)[0].replace(shared.split(".")[0], "eyJhbGciOiJub25lIn0") + "."
    for bearer in (other, shared, unsigned, "a.b.c"):
        assert initialize(client, bearer).status_code == 401, bearer


def test_a_person_without_a_role_is_refused_and_logged_once(
    client: TestClient, idp: FakeIdP
) -> None:
    bearer = token(idp, roles=["nobody"])
    assert initialize(client, bearer).status_code == 401
    assert initialize(client, bearer).status_code == 401
    log = client.app.state.audit.entries()  # type: ignore[attr-defined]
    assert [(e.action, e.outcome) for e in log] == [("token", "refused")]


def test_without_the_settings_nothing_changes(tmp_path: Path, idp: FakeIdP) -> None:
    table = {k: v for k, v in TABLE.items() if not k.startswith("mcp_")}
    for client in serve(tmp_path, idp, table):
        assert client.get(METADATA).status_code == 404
        refused = client.post("/mcp", json=INITIALIZE, headers=HEADERS)
        assert refused.status_code == 401
        assert "resource_metadata" not in refused.headers.get("www-authenticate", "")
        assert initialize(client, token(idp)).status_code == 401


@pytest.mark.parametrize("missing", ["mcp_audience", "mcp_scope"])
def test_the_audience_and_scope_go_together(missing: str) -> None:
    with pytest.raises(AuthConfigError, match="both"):
        parse_auth({k: v for k, v in TABLE.items() if k != missing})


def test_the_endpoint_answers_without_a_slash_when_the_workspace_is_built(
    tmp_path: Path,
) -> None:
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text('<base href="/" />')
    settings = Settings(repositories=(), state_dir=tmp_path / "state", rescan_seconds=0)
    with TestClient(create_app(settings, static_dir=static), base_url="http://localhost") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=HEADERS).status_code == 200
