"""Checks every variant must pass before a creative sees it.

Each rule takes the variant, the brief and the variants kept so far, and returns a
Rejection or None. The banned-claim list is an example policy, meant to be edited.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from .models import MIN_SECONDS, PLATFORMS, Brief, Rejection, Variant

MAX_HOOK_WORDS = 12
DUPLICATE_THRESHOLD = 0.7
BANNED_CLAIMS = [
    r"\bguaranteed\b",
    r"#\s?1\b",
    r"\bbest game ever\b",
    r"\breal (cash|money)\b",
    r"\bfree (cash|money)\b",
]
_BANNED = [re.compile(p, re.IGNORECASE) for p in BANNED_CLAIMS]

Rule = Callable[[Variant, Brief, list[Variant]], Rejection | None]


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", text.lower()))


def hook_length(v: Variant, brief: Brief, kept: list[Variant]) -> Rejection | None:
    n = len(v.hook.split())
    if n == 0:
        return Rejection("hook_length", "hook is empty")
    if n > MAX_HOOK_WORDS:
        return Rejection("hook_length", f"hook has {n} words, limit is {MAX_HOOK_WORDS}")
    return None


def banned_claims(v: Variant, brief: Brief, kept: list[Variant]) -> Rejection | None:
    text = " ".join([v.hook, v.cta, *[s.text for s in v.scenes]])
    for pattern in _BANNED:
        m = pattern.search(text)
        if m:
            return Rejection("banned_claims", f"contains banned claim {m.group(0)!r}")
    return None


def duration(v: Variant, brief: Brief, kept: list[Variant]) -> Rejection | None:
    limit = PLATFORMS[brief.platform]
    total = v.total_seconds
    if total > limit:
        return Rejection("duration", f"{total}s is over the {limit}s limit for {brief.platform}")
    if total < MIN_SECONDS:
        return Rejection("duration", f"{total}s is under the {MIN_SECONDS}s minimum")
    return None


def cta_present(v: Variant, brief: Brief, kept: list[Variant]) -> Rejection | None:
    if not v.cta.strip():
        return Rejection("cta_present", "no call to action")
    return None


def playable_valid(v: Variant, brief: Brief, kept: list[Variant]) -> Rejection | None:
    p = v.playable or {}
    if not p.get("mechanic"):
        return Rejection("playable_valid", "playable config has no mechanic")
    d = p.get("duration_s")
    if not isinstance(d, (int, float)) or not 5 <= d <= 30:
        return Rejection("playable_valid", f"playable duration_s must be 5 to 30, got {d!r}")
    return None


def near_duplicate(v: Variant, brief: Brief, kept: list[Variant]) -> Rejection | None:
    mine = _tokens(v.hook)
    if not mine:
        return None
    for other in kept:
        theirs = _tokens(other.hook)
        union = mine | theirs
        if union and len(mine & theirs) / len(union) >= DUPLICATE_THRESHOLD:
            return Rejection("near_duplicate", f"hook is nearly identical to {other.id}")
    return None


DEFAULT_RULES: list[Rule] = [hook_length, banned_claims, duration, cta_present, playable_valid, near_duplicate]


def check(v: Variant, brief: Brief, kept: list[Variant], rules: list[Rule] | None = None) -> list[Rejection]:
    out = []
    for rule in rules or DEFAULT_RULES:
        r = rule(v, brief, kept)
        if r is not None:
            out.append(r)
    return out
