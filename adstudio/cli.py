"""Command line: generate, report, simulate, evaluate, serve."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .backends import BackendError, MockMediaBackend, make_text_backend
from .models import HOOK_STYLES, PLATFORMS, Brief, BriefError
from .pipeline import run
from .simulate import measure, simulate_usage
from .store import UsageStore


def cmd_generate(a: argparse.Namespace) -> int:
    brief = Brief(a.game, a.genre, a.platform, a.hook_style, a.audience, a.n)
    text = make_text_backend(a.backend, model=a.model, noise=a.noise)
    try:
        result = run(brief, text, media=MockMediaBackend(), out_dir=Path(a.out), seed=a.seed)
    except (BriefError, BackendError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    store = UsageStore(a.db)
    store.log_run(result, user=a.user, backend=text.name)
    store.close()
    print(f"kept {len(result.kept)} of {result.requested} wanted in {result.rounds} round(s); "
          f"{len(result.rejected)} rejected")
    for v in result.kept:
        print(f"  {v.id}  {v.total_seconds:>5}s  {v.hook}")
    for v, rs in result.rejected:
        print(f"  REJECTED {v.id}: " + "; ".join(f"{r.rule} ({r.message})" for r in rs))
    print(f"storyboards and playable configs written to {a.out}/")
    return 0


def cmd_report(a: argparse.Namespace) -> int:
    synthetic = {"all": None, "real": False, "synthetic": True}[a.scope]
    store = UsageStore(a.db)
    rep = store.report(synthetic=synthetic)
    store.close()
    if a.json:
        print(json.dumps(rep, indent=2))
        return 0
    print(f"scope: {a.scope}")
    print(f"runs: {rep['runs']}  requested: {rep['variants_requested']}  kept: {rep['variants_kept']}  "
          f"rejected: {rep['variants_rejected']}  keep rate: {rep['keep_rate']:.1%}  "
          f"avg rounds: {rep['avg_rounds']}")
    print("\nrejections by rule")
    for r in rep["by_rule"]:
        print(f"  {r['rule']:<16}{r['rejections']}")
    print("\nruns by user")
    for r in rep["by_user"]:
        print(f"  {r['user']:<14}{r['runs']:>4} runs  {r['kept']} kept  {r['rejected']} rejected")
    print("\nruns by day")
    for r in rep["by_day"]:
        print(f"  {r['day']}  {r['runs']:>3} runs  {r['kept']} kept")
    return 0


def cmd_simulate(a: argparse.Namespace) -> int:
    store = UsageStore(a.db)
    n = simulate_usage(store, runs=a.runs, days=a.days, seed=a.seed, noise=a.noise)
    store.close()
    print(f"logged {n} SIMULATED runs (synthetic=1) to {a.db}")
    return 0


def cmd_evaluate(a: argparse.Namespace) -> int:
    result = measure(briefs=a.briefs, noise=a.noise, seed=a.seed)
    text = json.dumps(result, indent=2)
    print(text)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8")
    return 0


def cmd_serve(a: argparse.Namespace) -> int:
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(db_path=a.db, backend_kind=a.backend), host=a.host, port=a.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="adstudio", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="turn a brief into checked variants")
    g.add_argument("game")
    g.add_argument("--genre", default="puzzle")
    g.add_argument("--platform", default="tiktok", choices=sorted(PLATFORMS))
    g.add_argument("--hook-style", default="question", choices=HOOK_STYLES)
    g.add_argument("--audience", default="casual players")
    g.add_argument("-n", type=int, default=5)
    g.add_argument("--backend", default="mock", help="mock | ollama | openai")
    g.add_argument("--model", default="llama3.1")
    g.add_argument("--noise", type=float, default=0.25, help="mock backend: share of variants with a planted flaw")
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--user", default="cli")
    g.add_argument("--out", default="output")
    g.add_argument("--db", default="usage.db")
    g.set_defaults(func=cmd_generate)

    r = sub.add_parser("report", help="usage report from the log")
    r.add_argument("--db", default="usage.db")
    r.add_argument("--scope", choices=["all", "real", "synthetic"], default="all")
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_report)

    s = sub.add_parser("simulate", help="log simulated runs so the report has something to show")
    s.add_argument("--db", default="usage.db")
    s.add_argument("--runs", type=int, default=120)
    s.add_argument("--days", type=int, default=14)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--noise", type=float, default=0.25)
    s.set_defaults(func=cmd_simulate)

    e = sub.add_parser("evaluate", help="measure fill rate and rejections on the mock backend")
    e.add_argument("--briefs", type=int, default=300)
    e.add_argument("--noise", type=float, default=0.25)
    e.add_argument("--seed", type=int, default=0)
    e.add_argument("--out", default="results/mock_eval.json")
    e.set_defaults(func=cmd_evaluate)

    w = sub.add_parser("serve", help="start the web app")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8000)
    w.add_argument("--db", default="usage.db")
    w.add_argument("--backend", default="mock")
    w.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
