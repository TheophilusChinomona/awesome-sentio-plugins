"""Per-session document grants: the only source of document content for tools. In memory only.

A grant is keyed by (agent, trusted session id, document id). It holds exactly what the user approved in Sentio
One: named sections, optional reference files, and whether the whole document was approved. It expires, can be
revoked, and is dropped when the document closes. Nothing is read from disk or the network.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .contract import ContractError

DEFAULT_TTL_SECONDS = 900.0
MAX_GRANTS = 64


@dataclass
class Grant:
    agent: str
    session_id: str
    document_id: str
    revision: str
    sections: dict[str, str]
    references: dict[str, str]
    whole_document: bool
    expires_at: float
    request_id: str = ""
    proposals: list[dict] = field(default_factory=list)
    state: str = "active"  # active | revoked | superseded | expired


class GrantStore:
    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        ttl: float = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._clock, self._ttl = clock, ttl
        self._lock = threading.Lock()
        self._grants: dict[tuple[str, str, str], Grant] = {}

    def grant(
        self,
        agent: str,
        session_id: str,
        document_id: str,
        revision: str,
        sections: dict[str, str],
        references: dict[str, str],
        whole_document: bool,
        request_id: str = "",
    ) -> Grant:
        """Open a grant. A newer grant for the same (agent, session, document) supersedes the older one."""
        if not agent or not session_id:
            raise ContractError(
                "no_trusted_context", "gateway did not bind a session and agent"
            )
        grant = Grant(
            agent,
            session_id,
            document_id,
            revision,
            dict(sections),
            dict(references),
            bool(whole_document),
            self._clock() + self._ttl,
            request_id,
        )
        key = (agent, session_id, document_id)
        with self._lock:
            self._sweep()
            if len(self._grants) >= MAX_GRANTS and key not in self._grants:
                raise ContractError("too_many_grants", "revoke an open document first")
            old = self._grants.get(key)
            if old is not None:
                old.state = "superseded"
            self._grants[key] = grant
        return grant

    def with_active(
        self, agent: str, session_ids, document_id: str, fn, revision: str | None = None
    ):
        """Run ``fn(grant)`` atomically while the grant is active. ``session_ids`` are the gateway-supplied
        ids for the caller (any non-empty one may match); ``fn`` must not call back into the store."""
        ids = [s for s in session_ids if s]
        if not agent or not ids:
            raise ContractError(
                "no_trusted_context", "gateway did not bind a session and agent"
            )
        with self._lock:
            self._sweep()
            grant = next(
                (
                    g
                    for s in ids
                    if (g := self._grants.get((agent, s, document_id))) is not None
                ),
                None,
            )
            if grant is None or grant.state != "active":
                raise ContractError(
                    "not_granted", "no active grant for this document in this session"
                )
            if revision is not None and revision != grant.revision:
                raise ContractError(
                    "stale_revision", "document revision changed since it was shared"
                )
            return fn(grant)

    def complete(self, grant: Grant, fn):
        """Finish a request's own grant: ``fn(grant)`` runs only if *this* grant is still the active one, then
        it is retired. An older request never touches a newer grant; a revoked, superseded or expired grant
        yields a refusal and no result."""
        key = (grant.agent, grant.session_id, grant.document_id)
        with self._lock:
            self._sweep()
            if grant.state != "active" or self._grants.get(key) is not grant:
                raise ContractError(
                    "grant_" + (grant.state if grant.state != "active" else "revoked"),
                    "the document grant ended before the review finished",
                )
            try:
                return fn(grant)
            finally:
                del self._grants[key]
                grant.state = "revoked"

    def abandon(self, grant: Grant) -> None:
        """Retire this grant only if it is still the current one (error paths)."""
        key = (grant.agent, grant.session_id, grant.document_id)
        with self._lock:
            if self._grants.get(key) is grant:
                del self._grants[key]
                grant.state = "revoked"

    def revoke(
        self, agent: str, session_id: str, document_id: str | None = None
    ) -> int:
        """Revoke one document, or every document of the session when ``document_id`` is None."""
        with self._lock:
            keys = [
                k
                for k in self._grants
                if k[0] == agent
                and k[1] == session_id
                and (document_id is None or k[2] == document_id)
            ]
            for k in keys:
                self._grants.pop(k).state = "revoked"
        return len(keys)

    def revoke_session(self, session_id: str) -> int:
        """Revoke every grant of a session, whichever agent held it (session end)."""
        with self._lock:
            keys = [k for k in self._grants if k[1] == session_id]
            for k in keys:
                self._grants.pop(k).state = "revoked"
        return len(keys)

    def _sweep(self) -> None:
        now = self._clock()
        for k in [k for k, g in self._grants.items() if g.expires_at <= now]:
            self._grants.pop(k).state = "expired"
