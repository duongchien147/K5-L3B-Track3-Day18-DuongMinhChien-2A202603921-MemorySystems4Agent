from dataclasses import replace
from types import SimpleNamespace

import pytest

import agent_advanced
import agent_baseline
from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent


def test_confidence_threshold_changes_profile_admission(config):
    cautious = AdvancedAgent(replace(config, state_dir=config.state_dir / "cautious"), True)
    permissive = AdvancedAgent(
        replace(config, confidence_threshold=0.4, state_dir=config.state_dir / "permissive"),
        True,
    )
    for agent in (cautious, permissive):
        agent.reply("linh", "learn", "Mình tên là Khánh Linh.")
        agent.reply("linh", "learn", "Có lẽ mình sống ở Tuy Hòa.")
        agent.reply("linh", "learn", "Mình thích cách giải thích rõ ràng khi có thể cho ví dụ.")

    def recall(agent):
        reopened = AdvancedAgent(agent.config, True)
        return reopened.reply("linh", "fresh", "Mình tên gì và sống ở đâu?")["response"]

    assert "Khánh Linh" in recall(cautious)
    assert "Tuy Hòa" not in recall(cautious)
    assert "Tuy Hòa" in recall(permissive)
    assert "Tuy Hòa" not in cautious.profile_store.read_text("linh")
    assert "Tuy Hòa" in permissive.profile_store.read_text("linh")
    assert "- response_style: rõ ràng" in cautious.profile_store.read_text("linh")


def test_decay_expires_in_active_and_reopened_threads(config, monkeypatch):
    monkeypatch.setenv("LAB_MEMORY_TTL_SECONDS", "60")
    now = [1000.0]
    monkeypatch.setattr(agent_advanced, "time", lambda: now[0], raising=False)
    agent = AdvancedAgent(config, True)
    agent.reply("linh", "learn", "Mình tên là Khánh Linh. Mình sống ở Hội An.")
    agent.reply("linh", "learn", "Mình chuyển đến Tuy Hòa.")
    now[0] = 1040
    agent.reply("linh", "learn", "Mình tên là Khánh Linh.")
    now[0] = 1059
    assert "Tuy Hòa" in agent.reply("linh", "before", "Mình sống ở đâu?")["response"]

    now[0] = 1060
    for current, thread in ((agent, "learn"), (AdvancedAgent(config, True), "fresh")):
        answer = current.reply("linh", thread, "Mình tên gì và sống ở đâu?")["response"]
        assert "Khánh Linh" in answer and "Tuy Hòa" not in answer and "Hội An" not in answer
    paused = AdvancedAgent(config, True)
    paused.reply("linh", "new-fact", "Mình sống ở Tam Kỳ.")
    assert "Tam Kỳ" in paused.reply("linh", "fresh", "Mình sống ở đâu?")["response"]

    monkeypatch.delenv("LAB_MEMORY_TTL_SECONDS")
    control = AdvancedAgent(replace(config, state_dir=config.state_dir / "control"), True)
    control.reply("linh", "learn", "Mình sống ở Tuy Hòa.")
    now[0] += 1000
    assert "Tuy Hòa" in control.reply("linh", "fresh", "Mình sống ở đâu?")["response"]


@pytest.mark.parametrize("agent_type,module", [
    (BaselineAgent, agent_baseline),
    (AdvancedAgent, agent_advanced),
])
def test_live_dispatch_uses_only_current_users_context(config, monkeypatch, agent_type, module):
    calls = []

    class Model:
        def invoke(self, messages):
            calls.append(messages)
            return SimpleNamespace(content="Đã nhận.", usage_metadata={"input_tokens": 12})

    def make_model(provider):
        assert provider is config.model
        return Model()

    monkeypatch.setattr(module, "build_chat_model", make_model, raising=False)
    live_config = replace(config, live_mode=True)
    assert agent_type(live_config, True).reply("linh", "same", "Xin chào.")["mode"] == "offline"
    assert not calls

    live = agent_type(live_config)
    live.reply("linh", "same", "Mình tên là Khánh Linh.")
    response = live.reply("mai", "same", "Mình tên gì?")
    assert response["mode"] == "live" and response["provider_input_tokens"] == 12
    assert "Khánh Linh" not in str(calls[-1])
    assert sum(turn["content"] == "Mình tên gì?" for turn in calls[-1]) == 1

    live.reply("linh", "fresh", "Mình tên gì?")
    assert ("Khánh Linh" in str(calls[-1])) is (agent_type is AdvancedAgent)


def test_failed_live_turn_keeps_advanced_state_unchanged(config, monkeypatch):
    class Model:
        def invoke(self, messages):
            raise TimeoutError("provider did not respond")

    monkeypatch.setattr(agent_advanced, "build_chat_model", lambda config: Model())
    agent = AdvancedAgent(replace(config, live_mode=True))
    with pytest.raises(TimeoutError):
        agent.reply("linh", "thread", "Mình tên là Khánh Linh.")
    assert agent.profile_store.read_text("linh") == ""
    assert agent.token_usage("thread") == agent.compaction_count("thread") == 0
    assert not agent.compact_memory.state
