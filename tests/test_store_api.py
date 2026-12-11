from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from adstudio.api import create_app
from adstudio.backends import MockTextBackend
from adstudio.cli import main
from adstudio.models import Brief
from adstudio.pipeline import run
from adstudio.simulate import measure, simulate_usage
from adstudio.store import UsageStore

BRIEF = Brief(game="Block Rush", n_variants=4)


def test_log_run_and_report_add_up(tmp_path):
    store = UsageStore(tmp_path / "u.db")
    res = run(BRIEF, MockTextBackend(noise=0.5), max_rounds=4, seed=7)
    store.log_run(res, user="ana", backend="mock", ts=datetime(2026, 1, 5, 9, tzinfo=timezone.utc))
    store.log_run(res, user="ben", backend="mock", ts=datetime(2026, 1, 6, 9, tzinfo=timezone.utc))
    rep = store.report()
    assert rep["runs"] == 2
    assert rep["variants_kept"] == 2 * len(res.kept)
    assert rep["variants_rejected"] == 2 * len(res.rejected)
    assert [d["day"] for d in rep["by_day"]] == ["2026-01-05", "2026-01-06"]
    assert {u["user"] for u in rep["by_user"]} == {"ana", "ben"}
    assert sum(r["rejections"] for r in rep["by_rule"]) >= rep["variants_rejected"]
    expected_rate = len(res.kept) / (len(res.kept) + len(res.rejected))
    assert rep["keep_rate"] == pytest.approx(expected_rate, abs=1e-3)


def test_report_separates_synthetic_from_real_runs(tmp_path):
    store = UsageStore(tmp_path / "u.db")
    res = run(BRIEF, MockTextBackend(noise=0.0))
    store.log_run(res, user="real_person", backend="mock")
    store.log_run(res, user="sim_x", backend="mock", synthetic=True)
    store.log_run(res, user="sim_y", backend="mock", synthetic=True)
    assert store.report(synthetic=False)["runs"] == 1
    assert store.report(synthetic=True)["runs"] == 2
    assert store.report()["runs"] == 3
    assert {u["user"] for u in store.report(synthetic=False)["by_user"]} == {"real_person"}


def test_empty_report_is_all_zeros(tmp_path):
    rep = UsageStore(tmp_path / "u.db").report()
    assert rep["runs"] == 0 and rep["keep_rate"] == 0.0 and rep["by_day"] == []


def test_simulate_usage_logs_only_synthetic_rows(tmp_path):
    store = UsageStore(tmp_path / "u.db")
    simulate_usage(store, runs=20, days=5, seed=1)
    assert store.report(synthetic=True)["runs"] == 20
    assert store.report(synthetic=False)["runs"] == 0
    assert len(store.report()["by_day"]) <= 5


def test_measure_shows_refilling_helps():
    m = measure(briefs=60, noise=0.25, seed=0)
    assert m["max_rounds_3"]["fill_rate"] > m["max_rounds_1"]["fill_rate"]
    assert m["synthetic"] is True


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "u.db"), backend_kind="mock", out_dir=str(tmp_path / "out"))
    return TestClient(app)


def test_health_and_index(client):
    assert client.get("/health").json() == {"status": "ok", "backend": "mock"}
    page = client.get("/").text
    assert "Ad Variant Studio" in page and "<option>tiktok</option>" in page


def test_generate_endpoint_returns_variants_and_logs_the_run(client):
    r = client.post("/api/generate", json={"game": "Block Rush", "n_variants": 3, "user": "ana"})
    assert r.status_code == 200
    body = r.json()
    assert len(body["kept"]) == 3 and body["requested"] == 3
    rep = client.get("/api/report").json()
    assert rep["runs"] == 1 and rep["by_user"][0]["user"] == "ana"
    assert client.get("/api/report", params={"synthetic": True}).json()["runs"] == 0


def test_generate_rejects_a_bad_brief_with_422(client):
    assert client.post("/api/generate", json={"game": "x", "platform": "myspace"}).status_code == 422
    assert client.post("/api/generate", json={"game": "x", "n_variants": 0}).status_code == 422


def test_cli_generate_then_report_round_trip(tmp_path, capsys):
    db, out = str(tmp_path / "u.db"), str(tmp_path / "out")
    assert main(["generate", "Block Rush", "-n", "3", "--noise", "0", "--db", db, "--out", out, "--user", "me"]) == 0
    assert main(["report", "--db", db, "--scope", "real"]) == 0
    text = capsys.readouterr().out
    assert "kept 3 of 3" in text and "runs: 1" in text and "me" in text
    assert len(list((tmp_path / "out").glob("*.svg"))) == 3


def test_cli_reports_a_bad_brief_with_exit_code_2(tmp_path, capsys):
    assert main(["generate", " ", "--db", str(tmp_path / "u.db"), "--out", str(tmp_path / "o")]) == 2
    assert "error" in capsys.readouterr().err
