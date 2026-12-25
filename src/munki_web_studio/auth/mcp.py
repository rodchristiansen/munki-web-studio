"""Bearer-token checks for the MCP server.

MCP clients send the studio bearer token from `<command> login` (or a token an
administrator issues). The token names a server-side session, so signing out or
expiry ends MCP access too. Scopes carry the session's role and every role below
it, so a tool can require one.

A client can also sign in by itself. When `[auth]` names an audience and a scope
for MCP, the studio publishes OAuth protected resource metadata (RFC 9728) that
points at the sign-in provider, and accepts the access tokens the provider issues
for that audience. Those work on the MCP endpoint only, never on the web API.
"""

import asyncio
import hashlib
import logging
import threading
import time
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx
from fastmcp.server.auth import AccessToken, TokenVerifier
from pydantic import AnyHttpUrl
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from munki_web_studio.audit import AuditLog
from munki_web_studio.auth.config import AuthSettings
from munki_web_studio.auth.model import Role
from munki_web_studio.auth.oidc import OIDCClient, SignInError
from munki_web_studio.auth.sessions import SessionStore
from munki_web_studio.studio import STUDIO

logger = logging.getLogger(__name__)

METADATA_PREFIX = "/.well-known/oauth-protected-resource"


def _access(token: str, client: str, subject: str, name: str, role: Role) -> AccessToken:
    return AccessToken(
        token=token,
        client_id=client,
        scopes=[r.label.lower() for r in Role if r <= role],
        subject=subject,
        claims={"name": name, "role": role.label},
    )


class ProviderTokens:
    """Access tokens the sign-in provider issued for MCP, and the metadata that
    tells a client where to get one."""

    def __init__(
        self,
        settings: AuthSettings,
        client: Callable[[], OIDCClient | None],
        audit: Callable[[], AuditLog | None],
    ) -> None:
        self.settings = settings
        self._client = client
        self._audit = audit
        # Hash and expiry of each token already in the audit log.
        self._seen: dict[str, int] = {}
        self._lock = threading.Lock()

    @property
    def resource(self) -> str:
        return f"{self.settings.public_url}/mcp"

    @property
    def metadata_path(self) -> str:
        return f"{METADATA_PREFIX}{urlsplit(self.resource).path}"

    def metadata(self) -> dict[str, str | list[str]]:
        return {
            "resource": self.resource,
            "authorization_servers": [self.settings.issuer],
            "scopes_supported": [self.settings.mcp_scope],
            "bearer_methods_supported": ["header"],
            "resource_name": STUDIO.name,
        }

    def verify(self, token: str) -> AccessToken | None:
        client = self._client()
        if client is None:
            return None
        try:
            claims, expires = client.verify_access(token)
        except SignInError as failure:
            logger.info("Refused an MCP access token: %s", failure)
            return None
        except httpx.HTTPError:
            logger.warning("Could not reach the sign-in provider", exc_info=True)
            return None
        role = self.settings.role_for(claims.values)
        self._record(token, expires, claims.subject, claims.name, role)
        if role is None:
            return None
        access = _access(token, "provider", claims.subject, claims.name, role)
        access.expires_at = expires
        return access

    def _record(self, token: str, expires: int, subject: str, name: str, role: Role | None) -> None:
        """One audit entry for each token, as when the studio issues its own."""
        audit = self._audit()
        if audit is None:
            return
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            if digest in self._seen:
                return
            now = time.time()
            self._seen = {k: v for k, v in self._seen.items() if v > now}
            self._seen[digest] = expires
        audit.record(
            actor=subject,
            actor_name=name,
            interface="mcp",
            action="token",
            outcome="ok" if role else "refused",
            detail={"role": role.label} if role else {"reason": "no role"},
        )


class StudioTokenVerifier(TokenVerifier):
    def __init__(
        self, store: Callable[[], SessionStore | None], provider: ProviderTokens | None = None
    ) -> None:
        super().__init__()
        self._store = store
        self._provider = provider

    async def verify_token(self, token: str) -> AccessToken | None:
        store = self._store()
        session = store.get(token) if store else None
        if session is not None:
            user = session.user
            return _access(token, "studio", user.subject, user.name, user.role)
        # The studio's own tokens have no dots; a provider's JWT has two.
        if self._provider is None or token.count(".") != 2:
            return None
        return await asyncio.to_thread(self._provider.verify, token)

    # FastMCP asks these for the metadata routes and the 401 challenge.

    def get_routes(self, mcp_path: str | None = None) -> list[Route]:
        if self._provider is None:
            return []
        document = self._provider.metadata()

        async def metadata(request: Request) -> JSONResponse:
            return JSONResponse(document)

        return [Route(self._provider.metadata_path, metadata, methods=["GET"])]

    def _get_resource_url(self, path: str | None = None) -> AnyHttpUrl | None:
        return AnyHttpUrl(self._provider.resource) if self._provider else None

    def get_challenge_scopes(self, required_scopes: list[str] | None = None) -> list[str]:
        if self._provider and not required_scopes:
            return [self._provider.settings.mcp_scope]
        return super().get_challenge_scopes(required_scopes)
