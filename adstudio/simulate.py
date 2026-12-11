"""Simulated usage and a measurement of the pipeline on the mock backend.

Everything here is synthetic. Simulated runs are logged with synthetic=1 so a report can
separate them from real use.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from .backends import MockTextBackend
from .models import HOOK_STYLES, PLATFORMS, Brief
from .pipeline import run
from .store import UsageStore

GAMES = ["Block Rush", "Merge Garden", "Tiny Tower Defense", "Color Sort 3D", "Pixel Chef"]
GENRES = ["puzzle", "idle", "strategy", "casual", "arcade"]
USERS = ["sim_ana", "sim_ben", "sim_chloe", "sim_dev"]


def random_brief(rng: random.Random) -> Brief:
    return Brief(
        game=rng.choice(GAMES), genre=rng.choice(GENRES), platform=rng.choice(list(PLATFORMS)),
        hook_style=rng.choice(HOOK_STYLES), n_variants=rng.choice([3, 5, 8, 10]),
    )


def simulate_usage(store: UsageStore, runs: int = 120, days: int = 14, seed: int = 0, noise: float = 0.25) -> int:
    """Log `runs` simulated runs spread over `days` days, with a few users who use the tool unevenly."""
    rng = random.Random(seed)
    backend = MockTextBackend(noise=noise)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    weights = [4, 3, 2, 1]
    for i in range(runs):
        brief = random_brief(rng)
        result = run(brief, backend, seed=rng.randint(0, 10_000))
        ts = now - timedelta(days=rng.randint(0, days - 1), minutes=rng.randint(0, 600))
        store.log_run(result, user=rng.choices(USERS, weights)[0], backend=backend.name, ts=ts, synthetic=True)
    return runs


def measure(briefs: int = 300, noise: float = 0.25, seed: int = 0) -> dict:
    """How often does a single round fill the request, and how much does refilling help?"""
    rng = random.Random(seed)
    items = [random_brief(rng) for _ in range(briefs)]
    out: dict = {"briefs": briefs, "noise": noise, "backend": "mock", "synthetic": True}
    for rounds in (1, 3):
        backend = MockTextBackend(noise=noise)
        filled = kept = rejected = 0
        reasons: dict[str, int] = {}
        for i, b in enumerate(items):
            res = run(b, backend, seed=i, max_rounds=rounds)
            filled += res.filled
            kept += len(res.kept)
            rejected += len(res.rejected)
            for _, rs in res.rejected:
                for r in rs:
                    reasons[r.rule] = reasons.get(r.rule, 0) + 1
        out[f"max_rounds_{rounds}"] = {
            "fill_rate": round(filled / briefs, 4),
            "keep_rate": round(kept / (kept + rejected), 4),
            "rejections_by_rule": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
        }
    return out
