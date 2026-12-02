from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile

from vi_text import normalize_text, split_sentences

PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}

_SELF = r"(?:mình|tôi|em|tớ)"
_JOB_TERMS = (
    r"\b(?:bác sĩ|bán hàng|chuyên gia|chuyên viên|dược sĩ|giáo viên|giảng viên|họa sĩ|"
    r"kế toán|kiến trúc sư|kỹ sư|luật sư|lập trình viên|nhà báo|nhân viên|nhiếp ảnh gia|"
    r"quản lý|thợ|đầu bếp|điều dưỡng|tài xế|analyst|architect|designer|developer|"
    r"engineer|freelancer|manager|researcher|scientist|specialist|teacher|tester)\b"
)
_FACT_PATTERNS = {
    "name": (
        rf"\b{_SELF}\s+(?:tên(?:\s+là)?|gọi là)\s+(?!và\b)(?P<value>.+)",
        rf"\btên(?:\s+của)?\s+{_SELF}\s+là\s+(?P<value>.+)",
    ),
    "location": (
        rf"\b{_SELF}\s+(?:(?:hiện(?: tại)?|vẫn|đang|mới)\s+)*"
        r"(?:ở|(?:sống|sinh sống|định cư|chuyển sang sống)\s+(?:ở|tại))\s+(?P<value>.+)",
        rf"\b{_SELF}\s+(?:(?:vừa|mới|đã)\s+)?chuyển đến\s+(?P<value>.+)",
        r"(?:^|,\s*|\bvà\s+)(?:hiện(?: tại)?|giờ(?: đây)?)\s+(?:đang\s+)?(?:sống\s+)?ở\s+(?P<value>.+)",
        r"\b(?:nơi ở|chỗ ở)(?: hiện tại)?\s+(?:là|(?:đã )?(?:cập nhật|đổi|chuyển) từ .+? sang)\s+(?P<value>.+)",
        r"\b(?:giờ|nay)\s+(?:đang\s+)?(?:sống\s+ở|chuyển (?:sang sống ở|đến))\s+(?P<value>.+)",
    ),
    "profession": (
        r"\b(?:nghề(?: nghiệp)?|công việc)(?: hiện tại)?(?:\s+của (?:mình|tôi|em|tớ))?\s+(?:thì\s+)?(?:vẫn\s+)?là\s+(?P<value>.+)",
        rf"\b{_SELF}\s+(?:(?:hiện(?: tại)?|vẫn|đang)\s+)*làm nghề\s+(?P<value>.+)",
        rf"\b{_SELF}\s+(?:(?:hiện(?: tại)?|vẫn|đang)\s+)*làm\s+(?!việc\b)(?P<role>[^,;]+)",
        rf"\b{_SELF}\s+(?:hiện(?: tại)?\s+)?là\s+(?P<role>(?!con\b|bạn\b|người thân\b|anh\b|chị\b|em\b|vợ\b|chồng\b)[^,;]+)",
        r"(?:,\s*|\b(?:giờ|nay)\s+)(?:và\s+)?(?:đang làm|chuyển sang(?: làm)?)\s+(?!sống\b|việc\b|ở\b)(?P<role>.+)",
        rf"\b{_SELF}\b[^;]+?\bvà (?:đang )?làm\s+(?!việc\b)(?P<role>.+)",
    ),
    "response_style": (
        rf"\b{_SELF}\s+(?:vẫn\s+)?(?:muốn|thích)\s+(?:bạn\s+)?(?:câu trả lời|(?:style\s+)?trả lời|cách giải thích|cách trình bày)\s+(?P<value>.+)",
        r"\bstyle trả lời(?: cũng)?(?: vẫn giữ nguyên)?\s*:\s*(?P<value>.+)",
        r"^(?:khi|mỗi khi|mỗi lần)\b[^,]+,\s*hãy trả lời\s+(?P<value>.+)",
        rf"\b{_SELF}\s+thích\b[^.!?]+?\bvà cách giải thích\s+(?P<value>.+)",
    ),
    "interests": (
        rf"\b{_SELF}\s+(?:(?:đang|vẫn|rất|cũng)\s+)*(?:quan tâm(?: nhiều)? (?:đến|tới)|thích)\s+(?!cách\b|(?:các )?câu trả lời\b|style\b|trả lời\b|kiểu\b|tin này\b)(?P<value>.+)",
    ),
    "favorite_drink": (rf"\b(?:đồ uống|thức uống) yêu thích(?: của {_SELF})?\s+là\s+(?P<value>.+)",),
    "favorite_food": (rf"\bmón ăn yêu thích(?: của {_SELF})?\s+là\s+(?P<value>.+)",),
    "pet": (rf"\b{_SELF}\s+(?:đang\s+)?nuôi\s+(?P<value>.+)",),
}
_FACT_PATTERNS = {
    key: tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns)
    for key, patterns in _FACT_PATTERNS.items()
}
_JOB_PATTERN = re.compile(_JOB_TERMS, re.I)
_BOUNDARIES = {
    "name": r",|\s+(?:(?:và\s+)?(?:hiện|đang|sống ở|đến từ|năm nay)|và làm)\b",
    "location": r",|\s+(?:chứ|nhưng|dù|để|vì|trong giai đoạn|mỗi ngày|và (?:đang |vẫn |hiện )?(?:làm|sống)|còn các)\b",
    "profession": r",|\s+(?:chứ|nhưng|dù|nữa|cho|tại|ở|và (?:đang |vẫn )?(?:sống|làm))\b",
    "response_style": r"\s+(?:khi có thể|như mình từng nhắc|khi nói về)\b",
    "interests": r",?\s+và cách\b",
}
_NOISE = re.compile(
    r"\b(?:chỉ là (?:một )?(?:câu đùa|nơi|ví dụ)|mình đùa|tôi đùa|hay là chuyển sang|"
    r"chuyến công tác|đi công tác|để công tác|đi họp|qua họp|bay ra họp|đi du lịch|tạm thời cho)\b",
    re.IGNORECASE,
)
_RECALL_ACTION = re.compile(r"\b(?:nhắc lại|tóm tắt|hỏi lại|nhớ lại|nhớ xem|nhớ lại xem)\b", re.I)
_QUESTION_WORDS = re.compile(r"\b(?:gì|ở đâu|như thế nào|phải không|đúng không|hay không)\b", re.I)
_OTHER_SUBJECT = re.compile(
    r"""\b(?:bạn|chị|anh|em|mẹ|ba|bố|cha|ông|bà|chồng|vợ|con|sếp|đồng nghiệp|người yêu|bạn bè|gia đình)\s+$|["“‘]\s*$""",
    re.I,
)
_NON_ASSERTION = re.compile(
    rf"^(?:nếu\s+{_SELF}|giả sử|không phải|có phải)\b|"
    r"\b(?:chỉ đùa thôi|nói đùa thôi|chỉ là câu đùa)\b",
    re.I,
)
_TEMPORARY_LOCATION = re.compile(
    r"\b(?:hôm nay|hôm qua|ngày mai|cuối tuần(?: này)?|vài ngày|một đêm|\d+ ngày)\b",
    re.I,
)
_RESIDENCE_VERBS = re.compile(r"\b(?:sống|định cư|chuyển đến)\b", re.I)
_REQUESTS = {
    "name": r"\btên\b",
    "location": r"\b(?:nơi ở|chỗ ở|nơi (?:mình|tôi|em|tớ) (?:đang )?sống|ở đâu|sống tại|(?:đang|hiện|còn|vẫn|có|sống) ở)\b",
    "profession": r"\b(?:nghề(?: nghiệp)?|làm (?:gì|nghề gì)|công việc)\b",
    "response_style": r"\b(?:style|phong cách|kiểu trả lời|cách trả lời|trả lời như thế nào|cách giải thích)\b",
    "interests": r"\b(?:quan tâm|sở thích|thích gì)\b",
    "favorite_drink": r"\b(?:đồ uống|thức uống)\b",
    "favorite_food": r"\b(?:món ăn|món yêu thích)\b",
    "pet": r"\b(?:nuôi (?:con|gì)|thú cưng)\b",
}


def estimate_tokens(text: str) -> int:
    """Approximate one token per four characters, rounding up."""
    return (len(text.strip()) + 3) // 4


@dataclass
class UserProfileStore:
    """Store each user's Markdown profile in a separate directory."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        if not user_id or len(user_id.encode("utf-8")) > 120 or re.search(r"[/\\:\x00]", user_id):
            raise ValueError("Invalid user ID")
        reserved = re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[0-9]", user_id)
        if re.fullmatch(r"[a-z0-9_-]+", user_id) and not reserved:
            directory = user_id
        else:
            directory = "~" + user_id.encode("utf-8").hex()
        path = self.root_dir / directory / "User.md"
        if path.resolve() != self.root_dir.resolve() / directory / "User.md":
            raise ValueError("Profile path redirects to a different location")
        return path

    def read_text(self, user_id: str) -> str:
        try:
            with self.path_for(user_id).open(encoding="utf-8", newline="") as profile:
                return profile.read()
        except FileNotFoundError:
            return ""

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as temporary:
            pending = Path(temporary.name)
            try:
                temporary.write(content)
                temporary.close()
                pending.replace(path)
            finally:
                temporary.close()
                pending.unlink(missing_ok=True)
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        content = self.read_text(user_id)
        if not search_text or search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        try:
            return self.path_for(user_id).stat().st_size
        except FileNotFoundError:
            return 0


EXPLICIT_CONFIDENCE = 0.95
_TENTATIVE_CONFIDENCE = 0.45
_HEDGE = re.compile(
    rf"^(?:theo {_SELF},\s*)?(?:(?P<subject>{_SELF})\s+)?"
    r"(?:có lẽ|hình như|có thể|mình nghĩ là|tôi nghĩ là)(?:\s*[,;:]\s*|\s+)",
    re.I,
)
_PROFILE_TIMESTAMP = re.compile(r"<!-- memory-updated (\w+) ([0-9]+(?:\.[0-9]+)?) -->")


def extract_profile_updates(message: str) -> dict[str, str]:
    """Extract explicitly stated first-person facts and positive corrections."""
    return {
        key: value
        for key, (value, confidence) in profile_candidates(message).items()
        if confidence == EXPLICIT_CONFIDENCE
    }


def profile_candidates(message: str) -> dict[str, tuple[str, float]]:
    """Score explicit claims above hedged claims using visible cues in the sentence."""
    if re.search(r"\b(?:chỉ đùa thôi|nói đùa thôi)\b", message, re.I):
        return {}
    updates = {}
    for sentence in split_sentences(message):
        if sentence.endswith("?") or _QUESTION_WORDS.search(sentence):
            continue
        if _RECALL_ACTION.search(sentence) or _NON_ASSERTION.search(sentence):
            continue
        if _NOISE.search(sentence):
            continue
        # A correction often mentions the previous value before the positive clause.
        sentence = re.split(r",?\s+\b(?:nhưng thực ra|nhưng giờ|nhưng hiện tại)\b\s+", sentence, flags=re.I)[-1]
        hedge = _HEDGE.match(sentence)
        confidence = _TENTATIVE_CONFIDENCE if hedge else EXPLICIT_CONFIDENCE
        if hedge:
            subject = f"{hedge['subject']} " if hedge["subject"] else ""
            sentence = subject + sentence[hedge.end():]
        for key, patterns in _FACT_PATTERNS.items():
            for pattern in patterns:
                match = pattern.search(sentence)
                if not match or _OTHER_SUBJECT.search(sentence[:match.start()]):
                    continue
                groups = match.groupdict()
                value = groups.get("value") or groups["role"]
                if key in _BOUNDARIES:
                    value = re.split(_BOUNDARIES[key], value, maxsplit=1, flags=re.I)[0]
                value = value.strip(" \t.,!;:…")
                if groups.get("role") and not _JOB_PATTERN.search(value):
                    continue
                if key == "location":
                    value_start = match.start("value")
                    statement_start = sentence[:value_start]
                    if _TEMPORARY_LOCATION.search(value) or (
                        _TEMPORARY_LOCATION.search(statement_start)
                        and not _RESIDENCE_VERBS.search(sentence[match.start():value_start])
                    ):
                        continue
                if key == "response_style":
                    if re.match(r"(?:còn|thêm)\b", value, re.I):
                        continue
                    if re.search(r"\b(?:ngắn|gọn)\b", value, re.I) and "ngắn gọn" not in value.casefold():
                        value = f"ngắn gọn, {value}"
                if value and len(value) <= 160:
                    previous = updates.get(key)
                    if previous is None or confidence >= previous[1]:
                        updates[key] = (value, confidence)
                    break
    return updates


def _field_line(line: str) -> tuple[str, str]:
    key, separator, value = line.removeprefix("- ").partition(": ")
    return (key, value) if line.startswith("- ") and separator and key in PROFILE_FIELDS else ("", "")


def profile_facts(text: str) -> dict[str, str]:
    facts = {}
    for line in text.splitlines():
        key, value = _field_line(line)
        if key:
            facts[key] = value
    return facts


def update_profile_text(text: str, updates: dict[str, str]) -> str:
    """Rewrite recognized fields, retaining any preexisting free-form notes."""
    if not updates:
        return text
    facts = profile_facts(text)
    if all(facts.get(key) == value for key, value in updates.items()):
        return text
    facts.update(updates)
    notes = "\n".join(line for line in text.splitlines() if not _field_line(line)[0]).rstrip()
    fields = "\n".join(f"- {key}: {facts[key]}" for key in PROFILE_FIELDS if key in facts)
    return f"{notes or '# User profile'}\n\n{fields}\n"


def write_profile_fields(text: str, updates: dict[str, str], refreshed_at: float | None) -> str:
    """Keep timestamps and profile values in the same atomic Markdown write."""
    updated = update_profile_text(text, updates)
    if not updates or (refreshed_at is None and "<!-- memory-updated " not in updated):
        return updated
    lines = [
        line for line in updated.splitlines()
        if not ((match := _PROFILE_TIMESTAMP.fullmatch(line)) and match[1] in updates)
    ]
    if refreshed_at is not None:
        lines.extend(f"<!-- memory-updated {key} {refreshed_at:.6f} -->" for key in updates)
    return "\n".join(lines) + "\n"


def active_profile(text: str, ttl_seconds: float, now: float) -> tuple[str, dict[str, str]]:
    """Hide expired fields and return their values for filtering thread history."""
    visible = []
    expired = {}
    facts = profile_facts(text)
    for line in text.splitlines(keepends=True):
        match = _PROFILE_TIMESTAMP.fullmatch(line.rstrip("\r\n"))
        if match:
            key, refreshed_at = match.groups()
            if key in facts and ttl_seconds and now - float(refreshed_at) >= ttl_seconds:
                expired[key] = facts[key]
        else:
            visible.append(line)
    return "".join(line for line in visible if _field_line(line)[0] not in expired), expired


def message_facts(messages: list[dict[str, str]]) -> dict[str, str]:
    facts = {}
    for message in messages:
        if message["role"] == "user":
            facts.update(extract_profile_updates(message["content"]))
    return facts


def offline_response(message: str, facts: dict[str, str]) -> str:
    text = normalize_text(message).casefold()
    recall = "?" in text or _RECALL_ACTION.search(text) or _QUESTION_WORDS.search(text)
    if not recall:
        return "Mình đã ghi nhận." if extract_profile_updates(message) else "Mình đã đọc."
    requested = [key for key, pattern in _REQUESTS.items() if re.search(pattern, text)]
    if not requested and re.search(r"\b(?:tóm tắt|mô tả).{0,35}\bmình\b", text):
        requested = list(PROFILE_FIELDS)
    answers = [f"{PROFILE_FIELDS[key]}: {facts[key]}" for key in requested if key in facts]
    if not answers:
        return "Mình chưa có thông tin để trả lời."
    if any(key not in facts for key in requested):
        answers.append("Mình chưa có các thông tin còn lại.")
    return "\n".join(answers)


def scoped_thread_id(user_id: str, thread_id: str) -> str:
    return f"{len(user_id)}:{user_id}{thread_id}"


def summary_notes(text: str) -> list[str]:
    return [line.removeprefix("> ") for line in text.splitlines() if line.startswith("> ")]


def _summary(previous: str, messages: list[dict[str, str]], max_items: int) -> str:
    facts = profile_facts(previous)
    notes = summary_notes(previous)
    for message in messages:
        if message["role"] != "user":
            continue
        updates = extract_profile_updates(message["content"])
        if updates:
            facts.update(updates)
            continue
        excerpt = normalize_text(message["content"])
        if excerpt:
            notes.append(excerpt[:72].rstrip() + ("…" if len(excerpt) > 72 else ""))
    lines = [f"- {key}: {facts[key]}" for key in PROFILE_FIELDS if key in facts]
    if max_items > 0 and notes:
        unique_notes = list(dict.fromkeys(notes))
        recent_notes = unique_notes[1:][-(max_items - 1):] if max_items > 1 else []
        lines.extend(f"> {note}" for note in [unique_notes[0], *recent_notes])
    return "\n".join(lines)


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Keep stable facts plus a bounded number of short excerpts."""
    return _summary("", messages, max_items)


@dataclass
class CompactMemoryManager:
    """Compact older turns once the current context exceeds the threshold."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def append(self, thread_id: str, role: str, content: str) -> None:
        thread = self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})
        messages = thread["messages"]
        messages.append({"role": role, "content": content})
        older_count = len(messages) - max(0, self.keep_messages)
        tokens = estimate_tokens(thread["summary"]) + sum(estimate_tokens(msg["content"]) for msg in messages)
        if older_count > 0 and tokens > self.threshold_tokens:
            thread["summary"] = _summary(thread["summary"], messages[:older_count], max_items=2)
            del messages[:older_count]
            thread["compactions"] += 1

    def context(self, thread_id: str) -> dict[str, object]:
        thread = self.state.get(thread_id)
        if thread is None:
            return {"messages": [], "summary": "", "compactions": 0}
        return {**thread, "messages": [message.copy() for message in thread["messages"]]}

    def compaction_count(self, thread_id: str) -> int:
        thread = self.state.get(thread_id)
        return thread["compactions"] if thread is not None else 0
