from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import LabConfig, load_config
from memory_store import CompactMemoryManager, UserProfileStore


def make_config(tmp_path: Path) -> LabConfig:
    return replace(
        load_config(tmp_path),
        state_dir=tmp_path / "state",
        compact_threshold_tokens=100,
        compact_keep_messages=2,
    )


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("linh") == ""
    path = store.write_text("linh", "Ghi chú: trà, trà")
    store.write_text("mai", "Ghi chú: cacao")

    assert path.name == "User.md"
    assert store.edit_text("linh", "trà", "sữa")
    assert not store.edit_text("linh", "cacao", "nước")
    reopened = UserProfileStore(store.root_dir)
    assert reopened.read_text("linh") == "Ghi chú: sữa, trà"
    assert reopened.read_text("mai") == "Ghi chú: cacao"


def test_compact_trigger(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    memory = CompactMemoryManager(config.compact_threshold_tokens, config.compact_keep_messages)
    memory.append("road", "user", "Mình tên là Thu Giang.")
    memory.append("road", "user", "Ghi chú thiết kế: dùng pin dự phòng.")
    for index in range(5):
        memory.append("road", "user", f"Ghi chú dự án {index}. " * 80)
    memory.append("road", "user", "Đoạn mới")
    memory.append("road", "assistant", "Đã đọc")

    context = memory.context("road")
    assert context["compactions"] > 1
    assert "Thu Giang" in context["summary"]
    assert "dùng pin dự phòng" in context["summary"]
    assert context["messages"] == [
        {"role": "user", "content": "Đoạn mới"},
        {"role": "assistant", "content": "Đã đọc"},
    ]
    assert memory.compaction_count("other") == 0


def test_cross_session_recall(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for agent in (baseline, advanced):
        agent.reply("mai", "learn", "Mình tên là Tuyết Mai. Mình sống ở Hội An.")
        assert "Tuyết Mai" in agent.reply("mai", "learn", "Mình tên gì?")["response"]
        assert "Tuyết Mai" not in agent.reply("hoa", "learn", "Mình tên gì?")["response"]

    assert "Tuyết Mai" not in baseline.reply("mai", "fresh", "Mình tên gì?")["response"]
    advanced.reply("mai", "learn", "Mình không còn ở Hội An, giờ sống ở Tam Kỳ.")
    advanced.reply("mai", "learn", "Mình sống ở Quảng Ngãi phải không?")
    advanced.reply("mai", "learn", "Mình nuôi một chú mèo tên Mây.")
    advanced.reply("mai", "learn", "Nghề của mình là kỹ sư cơ khí. Mình làm bánh vào cuối tuần.")
    advanced.reply("mai", "learn", "Bạn mình làm bác sĩ. Vy hiện đang ở Nam Định.")
    advanced.reply("mai", "learn", "Mình chuyển đến Tuy Hòa. Chị mình sống ở Vũng Tàu.")
    advanced.reply("mai", "fresh", "Nhắc lại giúp mình tên và mình nuôi con gì.")
    restarted = AdvancedAgent(config, force_offline=True)
    answer = restarted.reply(
        "mai", "fresh", "Tên mình và nơi mình đang sống là gì? Mình nuôi con gì và làm nghề gì?"
    )["response"]
    assert all(fact in answer for fact in ("Tuyết Mai", "Tuy Hòa", "Mây", "kỹ sư cơ khí"))
    assert all(
        noise not in answer
        for noise in ("Hội An", "Tam Kỳ", "Quảng Ngãi", "Vũng Tàu", "Nam Định", "bánh", "bác sĩ")
    )

    restarted.reply("mai", "learn", "Giờ tôi sinh sống tại Thanh Hóa. Mình là giáo viên.")
    restarted.reply("mai", "learn", "Hôm nay mình ở Quy Nhơn.")
    restarted.reply("mai", "learn", "Hiện tại mình ở Hà Nội để công tác hai ngày.")
    answer = restarted.reply("mai", "new", "Hiện tại mình ở đâu và làm nghề gì?")["response"]
    assert "Thanh Hóa" in answer and "giáo viên" in answer
    assert all(noise not in answer for noise in ("Quy Nhơn", "Hà Nội", "Tuy Hòa", "kỹ sư cơ khí"))


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for agent in (baseline, advanced):
        agent.reply("lan", "long", "Mình tên là Kim Lan.")
        for index in range(20):
            agent.reply("lan", "long", f"Mẩu ghi chú {index}. " * 65)
        assert "Kim Lan" in agent.reply("lan", "long", "Mình tên gì?")["response"]

    assert advanced.compaction_count("long") > 0
    assert advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")
    recap = advanced.reply("lan", "long", "Tóm tắt cuộc trò chuyện.")["response"]
    assert "Mẩu ghi chú 0." in recap
