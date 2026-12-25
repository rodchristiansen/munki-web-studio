# MCP server

Status: decided 2026-11-04 to build in; read and draft tools built 2026-11-05. This page is kept
identical in Munki Web Studio and Cimian Web Studio.

## What it is

Each studio includes an MCP server built with FastMCP, so AI agents and
assistants can work with a repository through the same rules as the browser. An
admin can ask an assistant "which manifests install ExampleEditor?", or "draft a
change moving ExampleEditor 2.10 into production", and review the result in the
studio's Changes view.

The MCP server is not a second backend. It is another front door to the same
domain services the FastAPI routes use, so validation, revision checks, roles,
and audit apply exactly as they do in the browser.

## Where it runs

- Mounted in the studio's FastAPI app at `/mcp`, over streamable HTTP, in the
  same process and release as the web app.
- A local stdio mode for running against a disposable fixture repository during
  development.
- Inside FleetMate, each studio's server is mounted under a prefix (`munki_`,
  `cimian_`) behind one combined `/mcp` endpoint. See `hosting.md`.

## Rules

1. **Agents draft; people publish.** Write tools create or extend a draft change
   set. No MCP tool saves to the repository, runs `makecatalogs`, commits, or
   publishes. Those stay explicit human actions in the studio.
2. **Same identity, same roles.** MCP clients sign in through the studio's OIDC
   provider (OAuth for remote clients). A Viewer's token gets read tools only; an
   Editor's token can also draft. There is no separate MCP key.
3. **Same fidelity.** Draft edits go through the adapter's surgical editor, so an
   agent's change produces the same minimal diff as a form edit.
4. **Attributed.** Every draft and tool call is audited with the user and the MCP
   client name.
5. **Bounded.** Results are paginated and size-limited. Scripts, icon data, and
   payload hashes are returned only when asked for by name.
6. **No execution.** No tool runs installer payloads, scripts, or shell commands.

## Signing in from the client

A client can use a token from the studio's command line, or sign in by itself.
For the second, set two more values in `[auth]`:

```toml
mcp_audience = "<the aud claim of access tokens for this studio>"
mcp_scope = "api://<application-id>/mcp"
```

With both set, the studio publishes OAuth protected resource metadata
([RFC 9728](https://www.rfc-editor.org/rfc/rfc9728)) at
`/.well-known/oauth-protected-resource/mcp`, names it in the `401` answer from
`/mcp`, and accepts the provider's access tokens there. The provider is the
authorization server; the studio issues no OAuth tokens of its own.

In the provider:

- Expose an API with that scope, as a delegated permission. Using the same
  application registration as the browser sign-in keeps a person's `sub`, and so
  their drafts, the same in both.
- Put the roles or groups named by `role_claim` in its access tokens.
- Register the MCP client, unless the provider lets clients register themselves.

A token is accepted only when the provider signed it, for the configured issuer
and audience, it has not expired, and its `scp` or `scope` claim holds the scope
(the whole value, or the part after the last `/`). That refuses ID tokens and
tokens an application gets for itself. It works on `/mcp` only, never on the web
API, so it can read and draft but not save.

The token endpoint the command line uses (`/auth/token`) takes ID tokens only, so an
access token cannot be traded for a studio session, even when both name one application.

The studio does not hold a session for these tokens: signing out of the studio
does not end them, and access lasts until the token expires. The audit log gets
one `token` entry for each.

## Tools

| Tool                  | Kind  | Purpose                                                            |
| --------------------- | ----- | ------------------------------------------------------------------ |
| `search_packages`     | Read  | Find pkginfo by name, version, category, catalog                   |
| `get_pkginfo`         | Read  | One pkginfo as typed fields, with its path and revision            |
| `get_manifest`        | Read  | One manifest with includes, items, and conditional items           |
| `where_used`          | Read  | Manifests and dependencies that reference a package                |
| `explain_conditions`  | Read  | A manifest's conditions as readable rules                          |
| `validate_repository` | Read  | Parse errors, missing references, include cycles, missing payloads |
| `list_changes`        | Read  | Open draft change sets and their diffs                             |
| `draft_pkginfo_edit`  | Draft | Propose field changes to one pkginfo                               |
| `draft_manifest_edit` | Draft | Propose adding, removing, or moving manifest items                 |
| `draft_catalog_move`  | Draft | Propose catalog membership changes for packages                    |

Resources expose the repository layout (`studio://layout`) and each studio's
field schema (`studio://fields`), so an agent knows which fields exist before it
proposes an edit.

Draft tools add to the caller's most recent open change set, or start one, unless
a `change_set` id is given. Each returns the draft with every file's diff, the
same view the studio's review shows. `draft_manifest_edit` takes `add`, `remove`
and `order` (a section's whole new list, for moving items) by section name.
`draft_catalog_move` changes the `catalogs` key of each pkginfo it is given; the
catalog files are rebuilt later by `makecatalogs`. Draft tools are annotated as
not read-only and not destructive, since they never touch the repository.

## Not yet decided

- Whether job tools (start `makecatalogs`, read job status) become available to
  Publisher tokens later, behind a confirmation step.
- The FastMCP version, pinned when the backend is scaffolded.
