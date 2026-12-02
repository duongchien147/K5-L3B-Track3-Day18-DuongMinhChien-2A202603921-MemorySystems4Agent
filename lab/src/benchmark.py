from __future__ import annotations

import json
import unicodedata
from argparse import ArgumentParser
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["conversations"] if isinstance(data, dict) else data


def _matching_facts(answer: str, expected: list[str]) -> int:
    normalized = unicodedata.normalize("NFC", answer).casefold()
    return sum(unicodedata.normalize("NFC", fact).casefold() in normalized for fact in expected)


def recall_points(answer: str, expected: list[str]) -> float:
    matched = _matching_facts(answer, expected)
    if not matched:
        return 0.0
    return 1.0 if matched == len(expected) else 0.5


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Award up to five points in proportion to the expected facts present."""
    return 5.0 * _matching_facts(answer, expected) / len(expected) if expected else 0.0


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    users = {conversation["user_id"] for conversation in conversations}
    before = sum(agent.memory_file_size(user) for user in users)
    threads = []
    recall_total = 0.0
    quality_total = 0.0
    questions = 0

    for index, conversation in enumerate(conversations):
        user = conversation["user_id"]
        training_thread = f"train-{index}"
        threads.append(training_thread)
        for turn in conversation["turns"]:
            agent.reply(user, training_thread, turn)

        for number, recall in enumerate(conversation["recall_questions"]):
            recall_thread = f"recall-{index}-{number}"
            threads.append(recall_thread)
            answer = agent.reply(user, recall_thread, recall["question"])["response"]
            expected = recall["expected_contains"]
            recall_total += recall_points(answer, expected)
            quality_total += heuristic_quality(answer, expected)
            questions += 1

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(thread) for thread in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(thread) for thread in threads),
        recall_score=recall_total / questions if questions else 0.0,
        response_quality=quality_total / questions if questions else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(user) for user in users) - before,
        compactions=sum(agent.compaction_count(thread) for thread in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    lines = [
        "| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        lines.append(
            f"| {row.agent_name} | {row.agent_tokens_only} | {row.prompt_tokens_processed} | "
            f"{row.recall_score:.3f} | {row.response_quality:.3f} | "
            f"{row.memory_growth_bytes} | {row.compactions} |"
        )
    return "\n".join(lines)


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    config = load_config(root)
    suites = (
        ("Standard", "conversations.json"),
        ("Long-Context Stress", "advanced_long_context.json"),
    )
    for index, (title, filename) in enumerate(suites):
        conversations = load_conversations(config.data_dir / filename)
        rows = []
        with TemporaryDirectory(prefix="memory-lab-") as directory:
            for agent_type, name in ((BaselineAgent, "Baseline"), (AdvancedAgent, "Advanced")):
                suite_config = replace(config, state_dir=Path(directory) / name.lower())
                agent = agent_type(suite_config, force_offline=True)
                rows.append(run_agent_benchmark(name, agent, conversations, suite_config))
        if index:
            print()
        print(f"## {title}\n")
        print(format_rows(rows))


def run_live_comparison() -> None:
    """Compare both modes on the same small, fabricated conversation."""
    config = load_config(Path(__file__).resolve().parents[2])
    if not config.live_mode:
        raise SystemExit("Live comparison requires LLM_PROVIDER, a model, and any credentials it needs.")
    demo = [{
        "id": "synthetic",
        "user_id": "bonus-demo",
        "turns": [
            "Mình tên là Khánh Linh. Mình sống ở Tuy Hòa.",
            "Mình chuyển đến Tam Kỳ.",
        ],
        "recall_questions": [{
            "question": "Mình tên gì và đang sống ở đâu? Trả lời ngắn gọn.",
            "expected_contains": ["Khánh Linh", "Tam Kỳ"],
        }],
    }]
    rows = []
    elapsed = {}
    try:
        with TemporaryDirectory(prefix="memory-lab-live-") as directory:
            for mode in ("Offline", "Live"):
                start = perf_counter()
                for agent_type, name in ((BaselineAgent, "Baseline"), (AdvancedAgent, "Advanced")):
                    state = Path(directory) / mode.lower() / name.lower()
                    variant = replace(config, state_dir=state)
                    agent = agent_type(variant, force_offline=mode == "Offline")
                    rows.append(run_agent_benchmark(f"{name} ({mode})", agent, demo, variant))
                elapsed[mode] = perf_counter() - start
    except Exception as error:
        raise SystemExit(
            f"Live comparison failed ({type(error).__name__}). Check the provider, model and adapter."
        ) from None
    print(f"## Live comparison ({config.model.provider} / {config.model.model_name})\n")
    print("Synthetic data. One conversation, two training turns and one fresh-thread recall per agent.")
    print("Token columns use the lab estimator in both modes.")
    print(format_rows(rows))
    print(f"Wall clock (both agents): Offline {elapsed['Offline']:.2f}s; Live {elapsed['Live']:.2f}s.")


if __name__ == "__main__":
    parser = ArgumentParser(description="Benchmark the offline memory lab or compare with a live provider.")
    parser.add_argument("--live", action="store_true", help="Run the small, synthetic optional live comparison.")
    if parser.parse_args().live:
        run_live_comparison()
    else:
        main()
