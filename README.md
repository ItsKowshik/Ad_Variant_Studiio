# Ad Variant Studio

An internal tool for a mobile game creative team. It turns one ad brief into a batch of ad variants (hook, short video script, shot list, playable-ad config), rejects the variants that break a rule with a reason, and logs every run so the team can see how the tool is used.

I built it to practise one job: put an AI tool in front of non-engineers, keep the output checkable, and measure whether people use it. **The model parts are mocked.** No image or video model is called, no real ad has been generated, and no real users have used it. See [What is and is not measured](#what-is-and-is-not-measured).

![Example storyboard](examples/storyboard_example.png)

## How it works

```
brief -> text backend -> rules -> kept / rejected (with reasons) -> storyboard + playable config
                           ^                |
                           +-- refill ------+        every run -> SQLite usage log -> report
```

1. A brief names the game, genre, platform, hook style and how many variants are wanted.
2. A **text backend** proposes variants. Backends are small classes, so a new model is one file:
   - `mock`: deterministic templates, with a share of variants given a planted flaw so the rules have something to catch.
   - `ollama` and `openai`: ask any chat endpoint for JSON variants. Replies are parsed and validated. Tested with scripted replies only.
3. **Rules** check every variant: hook length (at most 12 words), banned claims (an example policy list, edit it), duration for the platform, call to action present, playable config valid, and near-duplicate hooks. A rejected variant keeps its reasons, so a person can see why.
4. If too few variants pass, the pipeline asks the backend again for the shortfall, up to three rounds.
5. A **media backend** writes a storyboard SVG and a playable-config JSON for each kept variant. The mock one draws text frames. It is a placeholder for an image or video model.
6. Every run is written to SQLite (user, game, platform, backend, counts, rounds, time) with one row per rejection. `report` summarises usage by day, user and rule.

## Quick start

```bash
pip install -r requirements-dev.txt
python -m pytest -q                                   # 39 tests

python -m adstudio generate "Block Rush" -n 5          # CLI, writes output/ and usage.db
python -m adstudio report                              # usage report
python -m adstudio serve                               # web form at http://127.0.0.1:8000
python -m adstudio simulate --runs 120                 # simulated usage, marked synthetic
python -m adstudio evaluate                            # measure the pipeline on the mock backend
```

Use a real text model by running Ollama locally and passing `--backend ollama --model llama3.1`, or `--backend openai` with a compatible endpoint. I have not run either against a live model.

The web app has one form for creatives and these endpoints: `GET /health`, `POST /api/generate`, `GET /api/report?synthetic=false`.

Docker: `docker build -t adstudio .` then `docker run -p 8000:8000 -v adstudio-data:/data adstudio`. I have not built the image here, because no Docker daemon was available.

## What is and is not measured

All numbers below come from the mock backend, so they describe the pipeline and not any model.

| Measurement (300 simulated briefs, 25% of mock variants given a planted flaw) | One round | Up to three rounds |
|---|---|---|
| Requests fully filled | 21% | 90% |
| Variants that pass the rules | 74.6% | 74.3% |

- The 74% pass rate follows from the planted-flaw setting, so it says nothing about how good real model output is. The useful result is the first row: refilling lifts fully filled requests from 21% to 90%.
- `results/mock_eval.json` has the per-rule rejection counts. `results/simulated_usage_report.json` is a report over 120 simulated runs. Simulated runs are stored with `synthetic=1`, and `report --scope real` excludes them.
- **Not measured:** output quality, ad performance, whether any creative would use it, behaviour of any real text, image or video model, and cost. The banned-claim list and the platform duration limits are working examples, not any platform's official policy.

## Adding a model

A text backend needs `name` and `generate(brief, n, seed) -> list[Variant]`. A media backend needs `render(variant, out_dir) -> dict`. Wire one in `make_text_backend` in `adstudio/backends.py`. The rules and the usage log do not change, so a new model is checked and logged the same way as the old one.

## Layout

```
adstudio/        models, rules, backends, pipeline, store (SQLite log), simulate, api, cli
tests/           39 tests: rules, backends and JSON parsing, refill logic, usage log, API, CLI
examples/        sample storyboards and playable configs from a run
results/         mock evaluation and a simulated usage report
```

## Next steps

- Run the Ollama or OpenAI backend against a live model and compare its rejection rates with the mock numbers.
- Add an image or video backend behind the media interface.
- Record which variants a creative actually picks, so the report can show more than counts.
