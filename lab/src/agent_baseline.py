from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import estimate_tokens, message_facts, offline_response, scoped_thread_id


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """Offline agent with full history scoped to one user and thread."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}
        self.thread_sessions: dict[str, set[str]] = {}
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        scope = scoped_thread_id(user_id, thread_id)
        self.thread_sessions.setdefault(thread_id, set()).add(scope)
        return self._reply_offline(scope, message)

    def token_usage(self, thread_id: str) -> int:
        return sum(self.sessions[scope].token_usage for scope in self.thread_sessions.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(
            self.sessions[scope].prompt_tokens_processed
            for scope in self.thread_sessions.get(thread_id, ())
        )

    def compaction_count(self, thread_id: str) -> int:
        return 0

    def memory_file_size(self, user_id: str) -> int:
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        session = self.sessions.setdefault(thread_id, SessionState())
        session.messages.append({"role": "user", "content": message})
        prompt_tokens = sum(estimate_tokens(turn["content"]) for turn in session.messages)
        response = offline_response(message, message_facts(session.messages))
        session.messages.append({"role": "assistant", "content": response})
        session.token_usage += estimate_tokens(message) + estimate_tokens(response)
        session.prompt_tokens_processed += prompt_tokens
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _maybe_build_langchain_agent(self):
        raise NotImplementedError("Live mode is optional and is not configured for this lab.")
