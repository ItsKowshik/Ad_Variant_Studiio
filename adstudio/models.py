"""Data types shared by every part of the tool."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Maximum ad length in seconds per platform. These are working limits for the tool,
# not an official statement of each platform's rules.
PLATFORMS: dict[str, int] = {
    "tiktok": 30,
    "instagram_reels": 30,
    "youtube_shorts": 45,
    "unity_ads": 30,
}
HOOK_STYLES = ("question", "challenge", "fail", "social_proof")
MIN_SECONDS = 5


class BriefError(ValueError):
    """The brief is missing something or asks for something unsupported."""


@dataclass(frozen=True)
class Brief:
    game: str
    genre: str = "puzzle"
    platform: str = "tiktok"
    hook_style: str = "question"
    audience: str = "casual players"
    n_variants: int = 5

    def validate(self) -> "Brief":
        if not self.game.strip():
            raise BriefError("game name is empty")
        if self.platform not in PLATFORMS:
            raise BriefError(f"platform must be one of {sorted(PLATFORMS)}, got {self.platform!r}")
        if self.hook_style not in HOOK_STYLES:
            raise BriefError(f"hook_style must be one of {list(HOOK_STYLES)}, got {self.hook_style!r}")
        if not 1 <= self.n_variants <= 50:
            raise BriefError("n_variants must be between 1 and 50")
        return self


@dataclass
class Scene:
    seconds: float
    text: str


@dataclass
class Variant:
    hook: str
    scenes: list[Scene]
    cta: str
    playable: dict = field(default_factory=dict)
    id: str = ""

    @property
    def total_seconds(self) -> float:
        return round(sum(s.seconds for s in self.scenes), 2)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["total_seconds"] = self.total_seconds
        return d


@dataclass
class Rejection:
    rule: str
    message: str


@dataclass
class RunResult:
    brief: Brief
    kept: list[Variant]
    rejected: list[tuple[Variant, list[Rejection]]]
    rounds: int
    requested: int
    seconds: float = 0.0

    @property
    def keep_rate(self) -> float:
        total = len(self.kept) + len(self.rejected)
        return len(self.kept) / total if total else 0.0

    @property
    def filled(self) -> bool:
        return len(self.kept) >= self.requested

    def to_dict(self) -> dict:
        return {
            "brief": asdict(self.brief),
            "requested": self.requested,
            "rounds": self.rounds,
            "seconds": round(self.seconds, 4),
            "kept": [v.to_dict() for v in self.kept],
            "rejected": [
                {"variant": v.to_dict(), "reasons": [asdict(r) for r in rs]} for v, rs in self.rejected
            ],
        }
