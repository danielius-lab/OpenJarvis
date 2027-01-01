"""Decide when the quick online brain should think before it answers."""

from __future__ import annotations

import re

# Most questions need no thinking, and thinking costs a second or two. These are
# the ones where the quick answer is often shallow or wrong.
_NEEDS_THOUGHT = re.compile(
    r"\b(?:why|explain|compare|versus|vs|difference between|better|best way|"
    r"pros and cons|worth it|should (?:i|we)|would you|what if|"
    r"how (?:can|could|should|would|do|does|did) (?!you\b)|"
    r"help me|advice|advise|recommend|suggest|plan|strategy|decide|choose|"
    r"think (?:about|through|of|hard|carefully|harder)|what do you think|"
    r"solve|calculate|figure out|work out|percent|probability|prove|"
    r"analy[sz]e|improve|essay|code|script|debug|"
    r"are you sure|that(?:'?s| is) (?:wrong|not right))",
    re.I,
)
_NUMBER = re.compile(r"\d[\d.,]*")
_SUM = re.compile(r"\d\s*(?:[-+*/x×÷%^]|times|plus|minus|divided by)\s*\d", re.I)
_MANY_WORDS = 30


def needs_thought(question: str) -> bool:
    """Whether *question* is worth a short wait for a better answer."""
    text = question.replace("\u2019", "'")
    return bool(
        _NEEDS_THOUGHT.search(text)
        or _SUM.search(text)
        or len(_NUMBER.findall(text)) >= 3
        # Somebody who tells a long story wants to be heard, not to wait.
        or ("?" in text and len(text.split()) >= _MANY_WORDS)
    )
