from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import estimate_tokens, message_facts, offline_response, scoped_thread_id
from model_provider import build_chat_model, input_tokens_from_usage, message_text


LIVE_INSTRUCTIONS = (
    "Trả lời ngắn gọn bằng ngôn ngữ của người dùng. Khi được hỏi thông tin cá nhân, "
    "chỉ dùng thông tin đã được cung cấp trong ngữ cảnh hiện tại. "
    "Nếu thiếu thông tin, nói rõ rằng bạn chưa biết và không suy đoán."
)


def invoke_live(model, messages: list[dict[str, str]]) -> dict[str, Any]:
    output = model.invoke(messages)
    usage = getattr(output, "usage_metadata", None) or {}
    return {
        "response": message_text(output),
        "mode": "live",
        "provider_input_tokens": input_tokens_from_usage([output]),
        "provider_output_tokens": usage.get("output_tokens"),
    }


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """Agent with full history scoped to one user and thread."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}
        self.thread_sessions: dict[str, set[str]] = {}
        self.langchain_agent = (
            self._maybe_build_langchain_agent() if self.config.live_mode and not force_offline else None
        )

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        scope = scoped_thread_id(user_id, thread_id)
        if self.langchain_agent is None:
            result = self._reply_offline(scope, message)
        else:
            result = self._reply_turn(scope, message, live=True)
        self.thread_sessions.setdefault(thread_id, set()).add(scope)
        return result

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
        return self._reply_turn(thread_id, message, live=False)

    def _reply_turn(self, thread_id: str, message: str, *, live: bool) -> dict[str, Any]:
        session = self.sessions.get(thread_id) or SessionState()
        current = {"role": "user", "content": message}
        prompt = [*session.messages, current]
        if live:
            prompt.insert(0, {"role": "system", "content": LIVE_INSTRUCTIONS})
            result = invoke_live(self.langchain_agent, prompt)
        else:
            result = {"response": offline_response(message, message_facts(prompt)), "mode": "offline"}
        prompt_tokens = sum(estimate_tokens(turn["content"]) for turn in prompt)
        response = result["response"]
        session.messages.extend([current, {"role": "assistant", "content": response}])
        session.token_usage += estimate_tokens(message) + estimate_tokens(response)
        session.prompt_tokens_processed += prompt_tokens
        self.sessions[thread_id] = session
        return {**result, "prompt_tokens": prompt_tokens}

    def _maybe_build_langchain_agent(self):
        return build_chat_model(self.config.model)
