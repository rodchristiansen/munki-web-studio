"""What the token endpoint accepts, and what refused requests cost."""

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from joserfc import jwt
from tests.unit.fake_idp import ISSUER, FakeIdP

from munki_web_studio.app import create_app
from munki_web_studio.auth.config import parse_auth
from munki_web_studio.auth.routes import ANONYMOUS_RECORDS_PER_MINUTE
from munki_web_studio.repository.config import Settings

# One application registration: the browser sign-in and MCP share an audience.
AUTH = parse_auth(
    {
        "mode": "oidc",
        "issuer": ISSUER,
        "client_id": "studio",
        "public_url": "http://localhost",
        "roles": {"Editor": ["editors"]},
        "mcp_audience": "studio",
        "mcp_scope": "api://studio/mcp",
    }
)


@pytest.fixture
def idp() -> FakeIdP:
    return FakeIdP()


@pytest.fixture
def key_fetches() -> list[str]:
    return []


@pytest.fixture
def client(tmp_path: Path, idp: FakeIdP, key_fetches: list[str]) -> Iterator[TestClient]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/jwks":
            key_fetches.append(request.url.path)
        return idp.handler(request)

    settings = Settings(repositories=(), state_dir=tmp_path / "state", rescan_seconds=0, auth=AUTH)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    app = create_app(settings, static_dir=tmp_path / "none", oidc_http=http)
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client


def token(idp: FakeIdP, header: dict[str, str] | None = None, **extra: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": "studio",
        "sub": "person-1",
        "iat": now,
        "exp": now + 300,
        "roles": ["editors"],
    } | extra
    return jwt.encode({"alg": "RS256", "kid": "test-key"} | (header or {}), claims, idp.key)


def trade(client: TestClient, bearer: str) -> int:
    return client.post("/auth/token", json={"id_token": bearer}).status_code


def test_an_id_token_is_traded(client: TestClient, idp: FakeIdP) -> None:
    assert trade(client, token(idp)) == 200
    assert trade(client, token(idp, {"typ": "JWT"}, typ="ID", azp="studio")) == 200


@pytest.mark.parametrize(
    ("header", "extra"),
    [
        ({}, {"scp": "mcp"}),
        ({}, {"scp": ""}),
        ({}, {"scope": "openid api://studio/mcp"}),
        ({}, {"azpacr": "1"}),
        ({}, {"appid": "daemon"}),
        ({}, {"idtyp": "app"}),
        ({}, {"typ": "Bearer"}),
        ({}, {"token_use": "access"}),
        ({"typ": "at+jwt"}, {}),
    ],
)
def test_an_access_token_for_the_same_audience_is_not(
    client: TestClient, idp: FakeIdP, header: dict[str, str], extra: dict[str, Any]
) -> None:
    assert trade(client, token(idp, header, **extra)) == 401


def test_junk_is_recorded_and_refetches_keys_only_so_often(
    client: TestClient, key_fetches: list[str]
) -> None:
    for _ in range(ANONYMOUS_RECORDS_PER_MINUTE * 3):
        assert trade(client, "a.b.c") == 401
        assert trade(client, "junk") == 401
    assert len(key_fetches) == 1
    log = client.app.state.audit.entries(limit=500)  # type: ignore[attr-defined]
    assert len(log) == ANONYMOUS_RECORDS_PER_MINUTE
