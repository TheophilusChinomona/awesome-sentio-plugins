# ruff: noqa: N999 -- Hermes loads plugins by their hyphenated manifest name.
"""sentio-document-editor: read-only Hermes tools and review RPC for Sentio One document editing (Phase 6.2.1).

The plugin never writes files. It sees only content that Sentio One sends in an approved review request.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .grants import GrantStore
from .reviewer import llm_reviewer
from .rpc import make_rpc
from .tools import SCHEMAS, make_tools

logger = logging.getLogger(__name__)
PLUGIN_VERSION = "0.1.1"


def register(ctx) -> GrantStore:
    store = GrantStore()

    def agent():
        return str(
            getattr(ctx, "profile_name", "") or ""
        )  # trusted: derived from the serving profile

    def reviewer():
        return llm_reviewer(ctx.llm) if getattr(ctx, "llm", None) is not None else None

    for name, handler in make_tools(store, agent).items():
        ctx.register_tool(
            name=name,
            toolset="sentio-document-editor",
            schema=SCHEMAS[name],
            handler=handler,
            description=SCHEMAS[name]["description"],
        )
    for name, handler in make_rpc(store, agent, reviewer, PLUGIN_VERSION).items():
        ctx.register_rpc(name, handler)
    ctx.register_hook(
        "on_session_end", lambda session_id="", **_: store.revoke_session(session_id)
    )
    skill = Path(__file__).parent / "skills" / "sentio-document-editor" / "SKILL.md"
    ctx.register_skill(
        "sentio-document-editor", skill, "Review documents with Sentio One safely."
    )
    return store
