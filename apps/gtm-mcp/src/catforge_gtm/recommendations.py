"""Select follow-ups for the summary the reader has seen. Never use UI text as evidence."""

import re
import unicodedata
from dataclasses import dataclass

from .brief import Answer, answer


def _key(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).lower()
    value = re.sub(r"(\d+)\.(\d+)", lambda m: m[0].rstrip("0").rstrip("."), value)
    return re.sub(r"[\s，,。！？、：:“”]", "", value)


@dataclass(frozen=True)
class Candidate:
    intent: str
    priority: int
    anchors: tuple[str, ...]
    conclusion: str
    item: Answer
    addressed: bool


class Suggestions:
    def __init__(self, summary: str):
        self.seen = _key(summary)
        self.clauses = [_key(s) for s in re.split(r"[，。；！？\n]|,(?!\d)", summary)]
        self.options: list[Candidate] = []
        self.visible_rules: set[str] = set()

    def contains(self, text: str) -> bool:
        return _key(text) in self.seen

    def covers_share(self, channel: str, percentage: str) -> bool:
        # A growth rate, a channel's share of all units and its share of the change are different facts.
        rate = re.compile(r"(?<![\d.])" + re.escape(_key(percentage) + "%"))
        return any(_key(channel) in part and rate.search(part) and
                   any(word in part for word in ("贡献", "增量", "新增", "增销", "减量", "减少量", "降幅中"))
                   for part in self.clauses)

    def offer(self, intent, priority, title, body, *refs, anchors=(), conclusion="", addressed=False):
        # Omit an overlong source-dependent option. Never cut a caveat off its answer.
        if len(title) <= 500 and len(body) <= 1200 and refs:
            self.options.append(Candidate(intent, priority, anchors, conclusion, answer(title, body, *refs), addressed))

    def _order(self, option: Candidate):
        connected = any(_key(word) in self.seen for word in option.anchors if word)
        # Connection to a summary can break a close tie. A missing input never outranks real evidence.
        return (option.priority - (2 if connected else 0), option.intent, option.item.question)

    def choose(self) -> list[Answer]:
        picked: list[Answer] = []
        intents = set()

        def order(option):
            claim = _key(option.conclusion)
            covered = (option.addressed or _key(option.item.answer) in self.seen or
                       bool(claim and claim in self.seen))
            return covered, self._order(option)

        for option in sorted(self.options, key=order):
            item = option.item
            if option.intent in intents or any(item.question == q.question or item.answer == q.answer for q in picked):
                continue
            picked.append(item)
            intents.add(option.intent)
            if len(picked) == 3:
                break
        return picked
