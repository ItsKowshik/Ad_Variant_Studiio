import json

import pytest

from adstudio.backends import (
    BackendError,
    LLMTextBackend,
    MockMediaBackend,
    MockTextBackend,
    make_text_backend,
    parse_variants,
)
from adstudio.models import Brief, BriefError, Scene, Variant
from adstudio.pipeline import run

BRIEF = Brief(game="Block Rush", genre="puzzle", platform="tiktok", n_variants=5)


def test_mock_backend_is_deterministic_for_a_seed():
    a = MockTextBackend().generate(BRIEF, 6, seed=3)
    b = MockTextBackend().generate(BRIEF, 6, seed=3)
    c = MockTextBackend().generate(BRIEF, 6, seed=4)
    assert [v.hook for v in a] == [v.hook for v in b]
    assert [v.hook for v in a] != [v.hook for v in c]


def test_clean_mock_fills_in_one_round_with_no_rejections():
    res = run(BRIEF, MockTextBackend(noise=0.0))
    assert len(res.kept) == 5 and res.rounds == 1 and res.rejected == [] and res.filled


def test_noisy_backend_gets_refilled_in_later_rounds():
    res = run(BRIEF, MockTextBackend(noise=0.6), max_rounds=6, seed=1)
    assert res.rejected, "noise should plant flaws that the rules reject"
    assert res.rounds > 1
    assert len(res.kept) <= BRIEF.n_variants
    assert all(not v.id == "" for v in res.kept)
    assert len({v.id for v in res.kept}) == len(res.kept)


def test_run_never_keeps_more_than_requested_and_stops_at_max_rounds():
    res = run(BRIEF, MockTextBackend(noise=1.0), max_rounds=2)
    assert res.rounds <= 2 and len(res.kept) <= 5


def test_kept_variants_pass_every_rule_again():
    from adstudio.rules import check

    res = run(BRIEF, MockTextBackend(noise=0.5), max_rounds=5, seed=2)
    for i, v in enumerate(res.kept):
        assert check(v, BRIEF, res.kept[:i]) == []


def test_invalid_brief_raises_before_any_backend_call():
    calls = []

    class Spy:
        name = "spy"

        def generate(self, brief, n, seed):
            calls.append(1)
            return []

    for bad in (Brief(game=" "), Brief(game="x", platform="myspace"), Brief(game="x", hook_style="nope"),
                Brief(game="x", n_variants=0)):
        with pytest.raises(BriefError):
            run(bad, Spy())
    assert calls == []


GOOD_REPLY = json.dumps({"variants": [{
    "hook": "Can you beat level 9?", "cta": "Play now",
    "scenes": [{"seconds": 3, "text": "Can you beat level 9?"}, {"seconds": 10, "text": "gameplay"}, {"seconds": 5, "text": "end card"}],
    "playable": {"mechanic": "tap_to_match", "duration_s": 15, "end_card": "store_badge"},
}]})


def test_parse_variants_accepts_plain_and_fenced_json():
    assert parse_variants(GOOD_REPLY)[0].hook == "Can you beat level 9?"
    assert parse_variants("```json\n" + GOOD_REPLY + "\n```")[0].total_seconds == 18


@pytest.mark.parametrize("bad", ["", "no json here", '{"variants": []}', '{"variants": [{"hook": "x"}]}', '{"nope": 1}'])
def test_parse_variants_rejects_unusable_replies(bad):
    with pytest.raises(BackendError):
        parse_variants(bad)


def test_llm_backend_uses_the_injected_chat_and_passes_the_brief_in_the_prompt():
    seen = {}

    def chat(system, user):
        seen["user"] = user
        return GOOD_REPLY

    res = run(Brief(game="Pixel Chef", n_variants=1), LLMTextBackend(chat, name="scripted"))
    assert res.kept[0].hook == "Can you beat level 9?"
    assert "Pixel Chef" in seen["user"] and "tiktok" in seen["user"]


def test_llm_backend_wraps_chat_failures_as_backend_errors():
    def boom(system, user):
        raise ConnectionError("down")

    with pytest.raises(BackendError):
        run(Brief(game="x", n_variants=1), LLMTextBackend(boom))


def test_run_keeps_partial_results_when_a_later_round_fails():
    calls = {"n": 0}

    class Flaky:
        name = "flaky"

        def generate(self, brief, n, seed):
            calls["n"] += 1
            if calls["n"] == 1:
                return [Variant("Can you beat level 3?", [Scene(3, "a"), Scene(10, "b"), Scene(5, "c")], "Play now",
                                {"mechanic": "tap", "duration_s": 15})]
            raise BackendError("second call failed")

    res = run(Brief(game="x", n_variants=3), Flaky())
    assert len(res.kept) == 1 and not res.filled


def test_unknown_backend_name_is_an_error():
    with pytest.raises(BackendError):
        make_text_backend("midjourney")


def test_media_backend_writes_storyboard_and_playable_config(tmp_path):
    res = run(BRIEF, MockTextBackend(noise=0.0), media=MockMediaBackend(), out_dir=tmp_path)
    for v in res.kept:
        svg = (tmp_path / f"{v.id}.svg").read_text()
        assert svg.startswith("<svg") and "Scene 1" in svg
        cfg = json.loads((tmp_path / f"{v.id}.playable.json").read_text())
        assert cfg["cta"] == v.cta and cfg["mechanic"] == v.playable["mechanic"]


def test_storyboard_text_is_escaped(tmp_path):
    v = Variant("Tom & Jerry <b>", [Scene(3, "a < b & c")], "Play", {"mechanic": "x"}, id="esc")
    MockMediaBackend().render(v, tmp_path)
    svg = (tmp_path / "esc.svg").read_text()
    assert "&amp;" in svg and "&lt;" in svg and "<b>" not in svg
