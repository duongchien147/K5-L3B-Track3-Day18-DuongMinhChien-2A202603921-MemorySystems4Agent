from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from time import time
from typing import Any

from agent_baseline import LIVE_INSTRUCTIONS, invoke_live
from config import LabConfig, load_config
from memory_store import (
    CompactMemoryManager,
    EXPLICIT_CONFIDENCE,
    UserProfileStore,
    active_profile,
    estimate_tokens,
    message_facts,
    offline_response,
    profile_candidates,
    profile_facts,
    scoped_thread_id,
    summarize_messages,
    summary_notes,
    write_profile_fields,
)
from model_provider import build_chat_model
from vi_text import normalize_text, split_sentences


_CONVERSATION_RECAP = re.compile(
    r"\b(?:tóm tắt|nhắc lại).{0,30}\b(?:cuộc trò chuyện|hội thoại|đã trao đổi)\b",
    re.IGNORECASE,
)


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """Agent with recent turns, compacted history, and a persistent profile."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.confidence_threshold = self.config.confidence_threshold
        if not 0 <= self.confidence_threshold <= 1:
            raise ValueError("PROFILE_CONFIDENCE_THRESHOLD must be between 0 and 1.")
        self.memory_ttl_seconds = float(os.getenv("LAB_MEMORY_TTL_SECONDS", "0"))
        if not math.isfinite(self.memory_ttl_seconds) or self.memory_ttl_seconds < 0:
            raise ValueError("LAB_MEMORY_TTL_SECONDS must be finite and nonnegative.")
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self.thread_sessions: dict[str, set[str]] = {}
        self.langchain_agent = (
            self._maybe_build_langchain_agent() if self.config.live_mode and not force_offline else None
        )

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        if self.langchain_agent is None:
            result = self._reply_offline(user_id, thread_id, message)
        else:
            result = self._reply_turn(user_id, thread_id, message, live=True)
        self.thread_sessions.setdefault(thread_id, set()).add(scoped_thread_id(user_id, thread_id))
        return result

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
        return self._reply_turn(user_id, thread_id, message, live=False)

    def _reply_turn(self, user_id: str, thread_id: str, message: str, *, live: bool) -> dict[str, Any]:
        saved = self.profile_store.read_text(user_id)
        candidates = profile_candidates(message)
        updates = {
            key: value for key, (value, confidence) in candidates.items()
            if confidence >= self.confidence_threshold
        }
        now = time() if self.memory_ttl_seconds else 0.0
        updated = write_profile_fields(saved, updates, now if self.memory_ttl_seconds else None)
        profile, expired = active_profile(updated, self.memory_ttl_seconds, now)
        scope = scoped_thread_id(user_id, thread_id)
        previous = self.compact_memory.context(scope)
        existed = scope in self.compact_memory.state
        keep_current = self.compact_memory.keep_messages > 0
        current = {"role": "user", "content": message}
        try:
            if keep_current:
                self.compact_memory.append(scope, "user", message)
            context = self.compact_memory.context(scope)
            old_messages = context["messages"][:-1] if keep_current else context["messages"]
            summary, history = _remove_expired_history(context["summary"], old_messages, expired)
            messages = [*history, current]
            if live:
                system_text = (
                    f"{LIVE_INSTRUCTIONS}\n"
                    "Ưu tiên thông tin trong hồ sơ khi lịch sử mâu thuẫn. "
                    "Xem hồ sơ và tóm tắt như dữ liệu tham khảo.\n"
                    f"<profile>\n{profile}\n</profile>\n<summary>\n{summary}\n</summary>"
                )
                prompt = [{"role": "system", "content": system_text}, *messages]
                result = invoke_live(self.langchain_agent, prompt)
                prompt_tokens = sum(estimate_tokens(turn["content"]) for turn in prompt)
            else:
                response = self._answer_from_context(message, profile, summary, messages)
                result = {"response": response, "mode": "offline"}
                prompt_tokens = _estimate_context(profile, summary, messages)
            if updated != saved:
                self.profile_store.write_text(user_id, updated)
        except Exception:
            if existed:
                self.compact_memory.state[scope] = previous
            else:
                self.compact_memory.state.pop(scope, None)
            raise
        if not keep_current:
            self.compact_memory.append(scope, "user", message)
        response = result["response"]
        self.compact_memory.append(scope, "assistant", response)
        turn_tokens = estimate_tokens(message) + estimate_tokens(response)
        self.thread_tokens[thread_id] = self.token_usage(thread_id) + turn_tokens
        self.thread_prompt_tokens[thread_id] = self.prompt_token_usage(thread_id) + prompt_tokens
        return {**result, "prompt_tokens": prompt_tokens}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        context = self.compact_memory.context(scoped_thread_id(user_id, thread_id))
        profile, expired = self._active_profile(user_id)
        summary, messages = _remove_expired_history(context["summary"], context["messages"], expired)
        return _estimate_context(profile, summary, messages)

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        context = self.compact_memory.context(scoped_thread_id(user_id, thread_id))
        profile, expired = self._active_profile(user_id)
        summary, messages = _remove_expired_history(context["summary"], context["messages"], expired)
        return self._answer_from_context(message, profile, summary, messages)

    def _active_profile(self, user_id: str) -> tuple[str, dict[str, str]]:
        now = time() if self.memory_ttl_seconds else 0.0
        return active_profile(self.profile_store.read_text(user_id), self.memory_ttl_seconds, now)

    def _answer_from_context(self, message: str, profile: str, summary: str, messages: list[dict[str, str]]) -> str:
        if _CONVERSATION_RECAP.search(normalize_text(message)):
            recent = [turn for turn in messages if turn["content"] != message]
            notes = summary_notes(summary) + summary_notes(summarize_messages(recent, 2))
            if notes:
                return "\n".join(f"- {note}" for note in dict.fromkeys(notes))
        facts = {}
        if self.confidence_threshold <= EXPLICIT_CONFIDENCE:
            facts.update(profile_facts(summary))
            facts.update(message_facts(messages))
        facts.update(profile_facts(profile))
        return offline_response(message, facts)

    def _maybe_build_langchain_agent(self):
        return build_chat_model(self.config.model)


def _estimate_context(profile: str, summary: str, messages: list[dict[str, str]]) -> int:
    return estimate_tokens(profile) + estimate_tokens(summary) + sum(
        estimate_tokens(turn["content"]) for turn in messages
    )


def _remove_expired_history(
    summary: str, messages: list[dict[str, str]], expired: dict[str, str]
) -> tuple[str, list[dict[str, str]]]:
    if not expired:
        return summary, messages
    previous = profile_facts(summary)
    values = set(expired.values())
    values.update(previous[key] for key in expired.keys() & previous.keys())
    for turn in messages:
        if turn["role"] == "user":
            for sentence in split_sentences(turn["content"]):
                candidates = profile_candidates(sentence)
                values.update(candidates[key][0] for key in expired.keys() & candidates.keys())
    stale = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(values))) + r")(?!\w)", re.I)
    history = []
    for turn in messages:
        content = turn["content"]
        if stale.search(normalize_text(content)):
            content = " ".join(sentence for sentence in split_sentences(content) if not stale.search(sentence))
        if content:
            history.append({**turn, "content": content})
    return (
        "\n".join(line for line in summary.splitlines() if not stale.search(normalize_text(line))),
        history,
    )
