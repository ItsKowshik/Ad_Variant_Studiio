"""Generate, check, and refill: keep asking the backend until enough variants pass."""

from __future__ import annotations

import time
from pathlib import Path

from .backends import BackendError, MediaBackend, TextBackend
from .models import Brief, Rejection, RunResult, Variant
from .rules import DEFAULT_RULES, Rule, check


def run(
    brief: Brief,
    text: TextBackend,
    media: MediaBackend | None = None,
    out_dir: Path | None = None,
    seed: int = 0,
    max_rounds: int = 3,
    rules: list[Rule] | None = None,
) -> RunResult:
    """Ask for variants, reject the ones that break a rule, and ask again for the shortfall.

    Rejected variants are kept with their reasons so a person can see why. A backend error in
    one round ends the run with what was kept so far, and the error is raised only when nothing
    was produced at all.
    """
    brief.validate()
    started = time.perf_counter()
    kept: list[Variant] = []
    rejected: list[tuple[Variant, list[Rejection]]] = []
    rounds = 0
    last_error: BackendError | None = None
    counter = 0

    while len(kept) < brief.n_variants and rounds < max_rounds:
        need = brief.n_variants - len(kept)
        rounds += 1
        try:
            batch = text.generate(brief, need, seed + rounds - 1)
        except BackendError as exc:
            last_error = exc
            break
        for v in batch:
            counter += 1
            v.id = f"s{seed}-v{counter:03d}"
            reasons = check(v, brief, kept, rules or DEFAULT_RULES)
            if reasons:
                rejected.append((v, reasons))
            elif len(kept) < brief.n_variants:
                kept.append(v)

    if not kept and not rejected and last_error is not None:
        raise last_error

    if media is not None and out_dir is not None:
        for v in kept:
            media.render(v, Path(out_dir))

    return RunResult(brief=brief, kept=kept, rejected=rejected, rounds=rounds,
                     requested=brief.n_variants, seconds=time.perf_counter() - started)
