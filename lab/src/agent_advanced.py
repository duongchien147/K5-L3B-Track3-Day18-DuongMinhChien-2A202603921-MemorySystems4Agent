from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from config import LabConfig, load_config
from memory_store import (
    CompactMemoryManager,
    UserProfileStore,
    estimate_tokens,
    extract_profile_updates,
    message_facts,
    offline_response,
    profile_facts,
    scoped_thread_id,
    summarize_messages,
    summary_notes,
    update_profile_text,
)
from vi_text import normalize_text


_CONVERSATION_RECAP = re.compile(
    r"\b(?:tóm tắt|nhắc lại).{0,30}\b(?:cuộc trò chuyện|hội thoại|đã trao đổi)\b",
    re.IGNORECASE,
)


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """Offline agent with recent turns, compacted history, and a persistent profile."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self.thread_sessions: dict[str, set[str]] = {}
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        self.thread_sessions.setdefault(thread_id, set()).add(scoped_thread_id(user_id, thread_id))
        return self._reply_offline(user_id, thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        return self.thread_tokens.get(thread_id, 0)

    def prompt_token_usage(self, thread_id: str) -> int:
        return self.thread_prompt_tokens.get(thread_id, 0)

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(
            self.compact_memory.compaction_count(scope)
            for scope in self.thread_sessions.get(thread_id, ())
        )

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        profile = self.profile_store.read_text(user_id)
        updated = update_profile_text(profile, extract_profile_updates(message))
        if updated != profile:
            self.profile_store.write_text(user_id, updated)

        scope = scoped_thread_id(user_id, thread_id)
        if self.compact_memory.keep_messages > 0:
            self.compact_memory.append(scope, "user", message)
            prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
            response = self._offline_response(user_id, thread_id, message)
        else:
            # Measure the live input before folding it into a summary with zero recent turns.
            prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id) + estimate_tokens(message)
            response = self._offline_response(user_id, thread_id, message)
            self.compact_memory.append(scope, "user", message)
        self.compact_memory.append(scope, "assistant", response)
        turn_tokens = estimate_tokens(message) + estimate_tokens(response)
        self.thread_tokens[thread_id] = self.token_usage(thread_id) + turn_tokens
        self.thread_prompt_tokens[thread_id] = self.prompt_token_usage(thread_id) + prompt_tokens
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        context = self.compact_memory.context(scoped_thread_id(user_id, thread_id))
        return (
            estimate_tokens(self.profile_store.read_text(user_id))
            + estimate_tokens(context["summary"])
            + sum(estimate_tokens(turn["content"]) for turn in context["messages"])
        )

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        context = self.compact_memory.context(scoped_thread_id(user_id, thread_id))
        if _CONVERSATION_RECAP.search(normalize_text(message)):
            recent = [turn for turn in context["messages"] if turn["content"] != message]
            notes = summary_notes(context["summary"]) + summary_notes(summarize_messages(recent, 2))
            if notes:
                return "\n".join(f"- {note}" for note in dict.fromkeys(notes))
        facts = profile_facts(context["summary"])
        facts.update(message_facts(context["messages"]))
        facts.update(profile_facts(self.profile_store.read_text(user_id)))
        return offline_response(message, facts)

    def _maybe_build_langchain_agent(self):
        raise NotImplementedError("Live mode is optional and is not configured for this lab.")
