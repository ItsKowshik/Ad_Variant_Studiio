"""Model backends. Adding a new model means writing one small class.

TextBackend.generate(brief, n, seed) returns n candidate variants. Backends in this file:

- MockTextBackend: deterministic templates with optional planted flaws. No network.
  It exists so the pipeline, the rules and the tests run anywhere. It is not a model.
- LLMTextBackend: asks any chat function for JSON variants. Ollama and
  OpenAI-compatible chat functions are provided. Tested with scripted replies only.
- MockMediaBackend: writes a storyboard SVG and a playable config as placeholders.
  No image or video model is called.
"""

from __future__ import annotations

import json
import random
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Protocol
from xml.sax.saxutils import escape

from .models import PLATFORMS, Brief, Scene, Variant

Chat = Callable[[str, str], str]


class BackendError(RuntimeError):
    """A backend failed or returned something unusable."""


class TextBackend(Protocol):
    name: str

    def generate(self, brief: Brief, n: int, seed: int) -> list[Variant]: ...


# ---------------------------------------------------------------- mock text backend

# Each style is (openers, subjects, endings). A hook is one of each, so hooks differ in several words.
_HOOKS = {
    "question": (
        ["Can you beat", "Think you can clear", "Who can finish", "Can you pass", "Could you survive"],
        ["level {n}", "the {adj} round", "this {genre} board", "stage {n}", "the {game} boss"],
        ["in {s} seconds?", "on one try?", "without losing?", "before time ends?", "today?"],
    ),
    "challenge": (
        ["Only {p} percent clear", "Bet you cannot finish", "Almost nobody beats", "Try to clear", "Prove you can master"],
        ["level {n}", "this {adj} level", "the last stage", "round {n}", "the {adj} board"],
        ["in {s} seconds", "with zero mistakes", "in {p} moves", "without help", "right now"],
    ),
    "fail": (
        ["Watch this run fail at", "He lost it all on", "One bad move ruins", "So close, then lost on", "Everything breaks at"],
        ["level {n}", "the {adj} board", "the final stage", "round {n}", "the {adj} combo"],
        ["in {s} seconds", "again and again", "right at the end", "for the {p}th time", "live"],
    ),
    "social_proof": (
        ["Players keep returning to", "Everyone is talking about", "Thousands are hooked on", "People cannot stop playing", "Fans are sharing"],
        ["{game}", "this {adj} game", "the {adj} levels", "{game} daily", "this {genre} hit"],
        ["after one session", "all week", "since launch", "day and night", "with friends"],
    ),
}
_ADJ = ["tricky", "colorful", "fast", "sneaky", "relaxing", "brutal", "tiny"]
_MIDDLES = [
    "Show the first move and the board changing",
    "Cut to a near miss with a close-up of the timer",
    "Show the combo chain and the score counting up",
    "Reveal the trick most players miss",
]
_CTAS = ["Play now", "Try it free", "Download and play", "Join the game"]
_MECHANICS = ["tap_to_match", "drag_to_connect", "swipe_to_clear", "timing_tap"]
_END_CARDS = ["store_badge", "level_preview", "score_card"]

_FLAWS = ("long_hook", "banned_claim", "too_long", "no_cta", "bad_playable", "repeat_hook")


class MockTextBackend:
    """Template generator. `noise` is the share of variants given a planted flaw."""

    name = "mock"

    def __init__(self, noise: float = 0.25):
        if not 0 <= noise <= 1:
            raise ValueError("noise must be between 0 and 1")
        self.noise = noise

    def generate(self, brief: Brief, n: int, seed: int) -> list[Variant]:
        rng = random.Random(f"{brief.game}|{brief.hook_style}|{seed}")
        out: list[Variant] = []
        for _ in range(n):
            opener, subject, ending = _HOOKS[brief.hook_style]
            hook = " ".join([rng.choice(opener), rng.choice(subject), rng.choice(ending)]).format(
                game=brief.game, genre=brief.genre, n=rng.randint(3, 40), adj=rng.choice(_ADJ),
                s=rng.choice([5, 8, 10, 15]), p=rng.choice([2, 5, 9, 12]),
            )
            cap = PLATFORMS[brief.platform]
            hook_s, mid_s = rng.choice([2, 3]), rng.choice([8, 10, 12])
            end_s = rng.choice([4, 5, 6])
            scenes = [
                Scene(hook_s, hook),
                Scene(mid_s, rng.choice(_MIDDLES)),
                Scene(min(end_s, max(cap - hook_s - mid_s, 3)), "End card with the store badge"),
            ]
            v = Variant(
                hook=hook, scenes=scenes, cta=rng.choice(_CTAS),
                playable={"mechanic": rng.choice(_MECHANICS), "duration_s": rng.choice([10, 15, 20]),
                          "end_card": rng.choice(_END_CARDS)},
            )
            if rng.random() < self.noise:
                self._plant_flaw(v, rng, out)
            out.append(v)
        return out

    @staticmethod
    def _plant_flaw(v: Variant, rng: random.Random, earlier: list[Variant]) -> None:
        flaw = rng.choice(_FLAWS)
        if flaw == "long_hook":
            v.hook += " and you will not believe what happens next when the timer runs out"
            v.scenes[0].text = v.hook
        elif flaw == "banned_claim":
            v.hook = "The #1 puzzle game, guaranteed fun"
            v.scenes[0].text = v.hook
        elif flaw == "too_long":
            v.scenes[1].seconds += 40
        elif flaw == "no_cta":
            v.cta = ""
        elif flaw == "bad_playable":
            v.playable = {"mechanic": "", "duration_s": 90}
        elif flaw == "repeat_hook" and earlier:
            v.hook = earlier[-1].hook
            v.scenes[0].text = v.hook


# ---------------------------------------------------------------- LLM text backend

SYSTEM = (
    "You write short mobile game video ads. Reply with JSON only, no commentary: "
    '{"variants": [{"hook": "...", "scenes": [{"seconds": 3, "text": "..."}], '
    '"cta": "...", "playable": {"mechanic": "...", "duration_s": 15, "end_card": "..."}}]}'
)


def build_prompt(brief: Brief, n: int) -> str:
    return (
        f"Game: {brief.game}. Genre: {brief.genre}. Platform: {brief.platform} "
        f"(max {PLATFORMS[brief.platform]} seconds). Audience: {brief.audience}. "
        f"Hook style: {brief.hook_style}. Write {n} different variants. "
        "Hooks are at most 12 words. Do not claim guaranteed results or real money prizes."
    )


def parse_variants(reply: str) -> list[Variant]:
    match = re.search(r"\{.*\}", reply, flags=re.DOTALL)
    if not match:
        raise BackendError("reply has no JSON object")
    try:
        data = json.loads(match.group(0))
        items = data["variants"]
        out = []
        for item in items:
            scenes = [Scene(float(s["seconds"]), str(s["text"])) for s in item["scenes"]]
            out.append(Variant(hook=str(item["hook"]), scenes=scenes, cta=str(item.get("cta", "")),
                               playable=dict(item.get("playable") or {})))
    except (ValueError, KeyError, TypeError) as exc:
        raise BackendError(f"reply JSON has the wrong shape: {exc}") from exc
    if not out:
        raise BackendError("reply has no variants")
    return out


class LLMTextBackend:
    name = "llm"

    def __init__(self, chat: Chat, name: str = "llm"):
        self.chat = chat
        self.name = name

    def generate(self, brief: Brief, n: int, seed: int) -> list[Variant]:
        try:
            reply = self.chat(SYSTEM, build_prompt(brief, n))
        except BackendError:
            raise
        except Exception as exc:  # network and server errors from the chat function
            raise BackendError(f"chat call failed: {exc}") from exc
        return parse_variants(reply)[:n]


def _post_json(url: str, payload: dict, headers: dict | None = None, timeout: float = 120) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise BackendError(f"request to {url} failed: {exc}") from exc


def ollama_chat(model: str = "llama3.1", base_url: str = "http://localhost:11434") -> Chat:
    def chat(system: str, user: str) -> str:
        data = _post_json(f"{base_url}/api/chat", {
            "model": model, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        })
        try:
            return data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise BackendError("unexpected Ollama response shape") from exc
    return chat


def openai_chat(model: str, base_url: str = "https://api.openai.com/v1", api_key: str = "") -> Chat:
    def chat(system: str, user: str) -> str:
        data = _post_json(f"{base_url}/chat/completions", {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }, headers={"Authorization": f"Bearer {api_key}"})
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise BackendError("unexpected chat completion response shape") from exc
    return chat


def make_text_backend(kind: str, **kw) -> TextBackend:
    if kind == "mock":
        return MockTextBackend(noise=kw.get("noise", 0.25))
    if kind == "ollama":
        return LLMTextBackend(ollama_chat(kw.get("model", "llama3.1")), name="ollama")
    if kind == "openai":
        return LLMTextBackend(openai_chat(kw.get("model", "gpt-4o-mini"), api_key=kw.get("api_key", "")), name="openai")
    raise BackendError(f"unknown text backend {kind!r}; use mock, ollama or openai")


# ---------------------------------------------------------------- media backend

class MediaBackend(Protocol):
    def render(self, variant: Variant, out_dir: Path) -> dict: ...


class MockMediaBackend:
    """Writes a storyboard SVG (text frames) and the playable config. No image model."""

    name = "mock-media"

    def render(self, variant: Variant, out_dir: Path) -> dict:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        svg_path = out_dir / f"{variant.id}.svg"
        cfg_path = out_dir / f"{variant.id}.playable.json"
        frame_w, frame_h, gap = 220, 150, 12
        width = len(variant.scenes) * (frame_w + gap) + gap
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{frame_h + 2 * gap + 20}" '
                 f'font-family="sans-serif" font-size="12">',
                 f'<text x="{gap}" y="16" font-weight="bold">{escape(variant.hook)}</text>']
        for i, scene in enumerate(variant.scenes):
            x = gap + i * (frame_w + gap)
            words, lines, line = scene.text.split(), [], ""
            for w in words:
                if len(line) + len(w) + 1 > 28:
                    lines.append(line)
                    line = w
                else:
                    line = f"{line} {w}".strip()
            lines.append(line)
            parts.append(f'<rect x="{x}" y="{20 + gap}" width="{frame_w}" height="{frame_h}" fill="#f2f4f7" stroke="#667085"/>')
            parts.append(f'<text x="{x + 8}" y="{20 + gap + 18}" fill="#344054">Scene {i + 1} ({scene.seconds:g}s)</text>')
            for j, ln in enumerate(lines[:6]):
                parts.append(f'<text x="{x + 8}" y="{20 + gap + 40 + j * 16}">{escape(ln)}</text>')
        parts.append("</svg>")
        svg_path.write_text("\n".join(parts), encoding="utf-8")
        cfg_path.write_text(json.dumps({"cta": variant.cta, **variant.playable}, indent=2), encoding="utf-8")
        return {"storyboard": str(svg_path), "playable": str(cfg_path)}
