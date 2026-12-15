"""Sentio document wire contract v1: strict validation, fail closed.

All ids and revisions are opaque strings. Routing (session, agent, profile, connection) is never part of
any payload; it is bound by the gateway context and any attempt to supply it is refused.
"""

from __future__ import annotations

import itertools
from typing import Any

VERSION = 1
MAX_ID = 256
MAX_SECTIONS = 200
MAX_REFERENCES = 50
MAX_SECTION_CHARS = 200_000
MAX_TOTAL_CHARS = 2_000_000
MAX_INSTRUCTION_CHARS = 8_000
MAX_PROPOSALS = 400
MAX_REASON = 4000

ROUTING_KEYS = frozenset(
    {
        "session",
        "session_id",
        "sessionId",
        "agent",
        "agent_id",
        "agentId",
        "profile",
        "profile_id",
        "profileId",
        "conversation_id",
        "conversationId",
        "connection",
        "connection_id",
        "connectionId",
        "gateway",
        "task_id",
        "taskId",
    }
)


class ContractError(Exception):
    """A refusal with a stable machine code. The gateway surfaces it as ``ContractError: <code>: <message>``."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


def reject_routing(payload: dict) -> None:
    found = sorted(ROUTING_KEYS.intersection(payload))
    if found:
        raise ContractError(
            "routing_not_accepted",
            f"routing is bound by the gateway, not supplied: {found}",
        )


def opaque(value: Any, field: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > MAX_ID
        or value != value.strip()
    ):
        raise ContractError(
            "invalid_params",
            f"{field} must be a non-empty opaque string up to {MAX_ID} chars",
        )
    return value


def text(value: Any, field: str, limit: int = MAX_SECTION_CHARS) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ContractError(
            "invalid_params", f"{field} must be a string up to {limit} chars"
        )
    return value


def check_version(payload: dict) -> None:
    v = payload.get("version")
    if isinstance(v, bool) or v != VERSION:
        raise ContractError(
            "unsupported_version", f"this plugin speaks version {VERSION}"
        )


def _items(payload: dict, key: str, limit: int, required: bool) -> dict[str, str]:
    raw = payload.get(key)
    if raw is None and not required:
        return {}
    if not isinstance(raw, list) or (required and not raw) or len(raw) > limit:
        raise ContractError(
            "invalid_params", f"{key} must be a list of 1..{limit} items"
        )
    out: dict[str, str] = {}
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ContractError("invalid_params", f"{key}[{i}] must be an object")
        item_id = opaque(item.get("id"), f"{key}[{i}].id")
        if item_id in out:
            raise ContractError("invalid_params", f"duplicate id in {key}")
        out[item_id] = text(item.get("text"), f"{key}[{i}].text")
    return out


def parse_review(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise ContractError("invalid_params", "params must be an object")
    reject_routing(payload)
    check_version(payload)
    sections = _items(payload, "sections", MAX_SECTIONS, True)
    references = _items(payload, "references", MAX_REFERENCES, False)
    if (
        sum(map(len, sections.values())) + sum(map(len, references.values()))
        > MAX_TOTAL_CHARS
    ):
        raise ContractError("too_large", "document content exceeds the request limit")
    return {
        "requestId": opaque(payload.get("requestId"), "requestId"),
        "documentId": opaque(payload.get("documentId"), "documentId"),
        "revision": opaque(payload.get("revision"), "revision"),
        "sections": sections,
        "references": references,
        "instruction": text(
            payload.get("instruction"), "instruction", MAX_INSTRUCTION_CHARS
        ),
    }


def locate(section_id: str, original: str, section_text: str) -> tuple[int, int]:
    """Return the span of ``original`` in the section. It must occur exactly once: a quote that matches
    twice has no unambiguous place to land, so it is refused rather than guessed. Raises ValueError."""
    start = section_text.find(original) if original else -1
    if start < 0:
        raise ValueError("original is not in the granted section")
    if section_text.find(original, start + 1) >= 0:
        raise ValueError(
            f"original is ambiguous: it occurs more than once in {section_id}"
        )
    return start, start + len(original)


def check_disjoint(spans: list[tuple[int, int]]) -> None:
    """Spans in one section must not overlap (an edit would shift or swallow the other); adjacent spans are fine."""
    ordered = sorted(spans)
    for (_, prev_end), (nxt_start, _) in itertools.pairwise(ordered):
        if nxt_start < prev_end:
            raise ContractError(
                "invalid_proposals", "proposals overlap within a section"
            )


def validate_proposals(raw: Any, sections: dict[str, str]) -> list[dict]:
    """Keep only proposals bound to a granted section whose ``original`` is an exact, unique quote of it.

    A section may carry several proposals when their quotes are disjoint. Overlapping, ambiguous, unknown or
    malformed proposals fail the whole call; a replacement identical to its original is a no-op and is omitted.
    """
    if not isinstance(raw, list) or len(raw) > MAX_PROPOSALS:
        raise ContractError(
            "invalid_proposals", "reviewer did not return a bounded list"
        )
    out = []
    spans: dict[str, list[tuple[int, int]]] = {}
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ContractError("invalid_proposals", f"proposal {i} is not an object")
        section_id = item.get("sectionId")
        original, replacement, reason = (
            item.get("original"),
            item.get("replacement"),
            item.get("reason"),
        )
        if not isinstance(section_id, str) or section_id not in sections:
            raise ContractError(
                "invalid_proposals",
                f"proposal {i} names a section that was not granted",
            )
        if not all(isinstance(v, str) for v in (original, replacement, reason)):
            raise ContractError(
                "invalid_proposals",
                f"proposal {i} needs string original, replacement and reason",
            )
        if len(replacement) > MAX_SECTION_CHARS or len(reason) > MAX_REASON:
            raise ContractError(
                "invalid_proposals", f"proposal {i} replacement or reason is too large"
            )
        try:
            span = locate(section_id, original, sections[section_id])
        except ValueError as exc:
            raise ContractError("invalid_proposals", f"proposal {i}: {exc}") from None
        if replacement == original:
            continue
        spans.setdefault(section_id, []).append(span)
        try:
            check_disjoint(spans[section_id])
        except ContractError:
            raise ContractError(
                "invalid_proposals",
                f"proposal {i} overlaps another proposal in {section_id}",
            ) from None
        out.append(
            {
                "id": f"p{len(out) + 1}",
                "sectionId": section_id,
                "original": original,
                "replacement": replacement,
                "reason": reason,
            }
        )
    return out
