"""Gateway RPC handlers (``handler(params, *, session_id)``): called by Sentio One, never reachable by the model."""

from __future__ import annotations

from collections.abc import Callable

from .contract import (
    VERSION,
    ContractError,
    check_version,
    opaque,
    parse_review,
    reject_routing,
    validate_proposals,
)
from .grants import GrantStore
from .reviewer import Reviewer


def _payload(params, session_id, profile):
    """Hermes forwards the original params alongside the authorised session ref."""
    if not isinstance(params, dict):
        raise ContractError("invalid_params", "params must be an object")
    body = dict(params)
    for key, trusted in (("session_id", session_id), ("profile", profile)):
        if key in body and (not trusted or body.pop(key) != trusted):
            raise ContractError("routing_not_accepted", "gateway context mismatch")
    reject_routing(body)
    return body


def make_rpc(
    store: GrantStore,
    agent: Callable[[], str],
    reviewer: Callable[[], Reviewer | None],
    plugin_version: str = "",
):
    def capabilities(params=None, session_id: str = "", **_):
        _payload({} if params is None else params, session_id, agent())
        return {
            "version": VERSION,
            "review": reviewer() is not None,
            "pluginVersion": plugin_version,
        }

    def review(params, session_id: str = "", **_):
        ag = agent()
        req = parse_review(_payload(params, session_id, ag))
        run = reviewer()
        if run is None:
            raise ContractError(
                "reviewer_unavailable", "no model facade on this gateway"
            )
        # Grant exactly what the user shared, for this session and document only.
        grant = store.grant(
            ag,
            session_id,
            req["documentId"],
            req["revision"],
            req["sections"],
            req["references"],
            whole_document=False,
            request_id=req["requestId"],
        )
        try:
            raw = run(req)
            validated = validate_proposals(raw, req["sections"])
        except BaseException:
            store.abandon(
                grant
            )  # only this request's own grant; a newer one is untouched
            raise

        def finish(g):
            # Under the store lock: the grant is still the active one, so tool proposals are final.
            merged = [
                {k: v for k, v in p.items() if k != "id"}
                for p in validated + g.proposals
            ]
            return validate_proposals(merged, req["sections"])

        proposals = store.complete(
            grant, finish
        )  # raises if revoked, superseded or expired meanwhile
        return {
            "version": VERSION,
            "requestId": req["requestId"],
            "documentId": req["documentId"],
            "revision": req["revision"],
            "proposals": proposals,
        }

    def revoke(params, session_id: str = "", **_):
        ag = agent()
        params = _payload(params, session_id, ag)
        if not session_id or not ag:
            raise ContractError("no_trusted_context")
        check_version(params)
        doc = params.get("documentId")
        count = store.revoke(
            ag, session_id, None if doc is None else opaque(doc, "documentId")
        )
        return {"version": VERSION, "revoked": count}

    return {
        "sentio.document.capabilities": capabilities,
        "sentio.document.review": review,
        "sentio.document.revoke": revoke,
    }
