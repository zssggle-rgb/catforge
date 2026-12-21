"""A second, lexical reading. Return opposite-period evidence, never a capability verdict."""
from difflib import SequenceMatcher
import re


def overlap(text, body):
    # Contiguous words, not isolated digits, boilerplate punctuation or unit equality.
    matches = SequenceMatcher(None, text.casefold(), body.casefold(), autojunk=False).get_matching_blocks()
    spans = [fragment for match in matches
             for fragment in re.findall(r"[\w℃°+-]+", text[match.a:match.a + match.size])
             if len(fragment) >= 4 and any(c.isalpha() for c in fragment)]
    return max(spans, key=len, default="")


def challenge(pair, reading):
    """Highlight the closest exact fragment in any other slot, including positioning."""
    result = []
    for n, (kind, old, new, note) in enumerate(reading):
        if kind not in {"新益", "少证"}:
            continue
        quote = note.partition(" → ")[0]
        opposite = pair.old if kind == "新益" else pair.new
        matches = []
        for i, (_, title, body) in sorted(opposite.slots.items()):
            for source in (title, body):
                token = overlap(quote, source)
                if token:
                    matches.append(dict(slot=i, common=token, text=source))
        result.append(dict(observation=n, side="old" if kind == "新益" else "new",
                           screening="possible_overlap" if matches else "unconfirmed", evidence=matches))
    return result
