import pytest

from adstudio.models import Brief, Scene, Variant
from adstudio.rules import check, DEFAULT_RULES

BRIEF = Brief(game="Block Rush", platform="tiktok")


def make(hook="Can you beat level 5?", scenes=None, cta="Play now", playable=None, id="v1"):
    return Variant(
        hook=hook,
        scenes=scenes or [Scene(3, hook), Scene(10, "Show the first move"), Scene(5, "End card")],
        cta=cta,
        playable=playable if playable is not None else {"mechanic": "tap_to_match", "duration_s": 15},
        id=id,
    )


def rules_hit(v, kept=()):
    return {r.rule for r in check(v, BRIEF, list(kept))}


def test_clean_variant_passes_every_rule():
    assert rules_hit(make()) == set()


def test_hook_length_limit_is_twelve_words():
    assert rules_hit(make(hook=" ".join(["word"] * 12))) == set()
    assert "hook_length" in rules_hit(make(hook=" ".join(["word"] * 13)))
    assert "hook_length" in rules_hit(make(hook=""))


@pytest.mark.parametrize("text", ["The #1 puzzle game", "Guaranteed fun", "Win real money today", "Get FREE CASH now"])
def test_banned_claims_are_found_case_insensitively(text):
    assert "banned_claims" in rules_hit(make(hook=text))


def test_banned_claim_in_a_later_scene_is_found():
    v = make(scenes=[Scene(3, "ok"), Scene(10, "this is the best game ever"), Scene(5, "end")])
    assert "banned_claims" in rules_hit(v)


def test_duration_is_checked_against_the_platform_limit_and_minimum():
    long = make(scenes=[Scene(20, "a"), Scene(20, "b")])
    short = make(scenes=[Scene(1, "a"), Scene(1, "b")])
    assert "duration" in rules_hit(long)
    assert "duration" in rules_hit(short)
    reels = Brief(game="x", platform="youtube_shorts")
    assert not [r for r in check(long, reels, []) if r.rule == "duration"]  # 40s fits 45s


def test_missing_cta_and_bad_playable_are_caught():
    assert "cta_present" in rules_hit(make(cta="  "))
    assert "playable_valid" in rules_hit(make(playable={}))
    assert "playable_valid" in rules_hit(make(playable={"mechanic": "tap", "duration_s": 90}))
    assert "playable_valid" in rules_hit(make(playable={"mechanic": "tap", "duration_s": "fast"}))


def test_near_duplicate_compares_with_variants_already_kept():
    first = make(hook="Can you beat level 5 today?", id="v1")
    same = make(hook="Can you beat level 5 today", id="v2")
    different = make(hook="Bet you cannot finish round 9 without help", id="v3")
    assert "near_duplicate" in rules_hit(same, [first])
    assert "near_duplicate" not in rules_hit(different, [first])
    assert "near_duplicate" not in rules_hit(same, [])


def test_every_default_rule_has_a_test_that_makes_it_fire():
    names = {r.__name__ for r in DEFAULT_RULES}
    assert names == {"hook_length", "banned_claims", "duration", "cta_present", "playable_valid", "near_duplicate"}
