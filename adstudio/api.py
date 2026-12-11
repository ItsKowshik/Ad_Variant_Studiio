"""Web app for creatives: one form, JSON API, and a usage report. Run with `adstudio serve`."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .backends import BackendError, MockMediaBackend, make_text_backend
from .models import HOOK_STYLES, PLATFORMS, Brief, BriefError
from .pipeline import run
from .store import UsageStore

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Ad Variant Studio</title>
<style>
body{font-family:system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;color:#1d2939}
label{display:block;margin:.6rem 0 .2rem;font-weight:600}
input,select{padding:.45rem;width:100%;box-sizing:border-box}
button{margin-top:1rem;padding:.6rem 1.2rem;font-size:1rem;cursor:pointer}
.card{border:1px solid #d0d5dd;border-radius:8px;padding:.8rem 1rem;margin:.8rem 0}
.bad{border-color:#f04438;background:#fef3f2}
.row{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
small{color:#667085}
</style></head><body>
<h1>Ad Variant Studio</h1>
<p><small>Text variants come from the selected backend. Storyboards and playable configs are placeholders; no image or video model is called.</small></p>
<form id="f">
<div class="row"><div><label>Game</label><input id="game" value="Block Rush" required></div>
<div><label>Genre</label><input id="genre" value="puzzle"></div></div>
<div class="row"><div><label>Platform</label><select id="platform">__PLATFORMS__</select></div>
<div><label>Hook style</label><select id="hook_style">__STYLES__</select></div></div>
<div class="row"><div><label>Variants wanted</label><input id="n" type="number" min="1" max="50" value="5"></div>
<div><label>Your name</label><input id="user" value="creative_1"></div></div>
<button>Generate</button></form>
<div id="out"></div>
<script>
const out = document.getElementById('out');
function el(tag, cls, text){const e=document.createElement(tag); if(cls)e.className=cls; if(text!==undefined)e.textContent=text; return e;}
document.getElementById('f').addEventListener('submit', async (ev) => {
  ev.preventDefault(); out.replaceChildren(el('p','','Working...'));
  const body = {game:game.value, genre:genre.value, platform:platform.value, hook_style:hook_style.value,
                n_variants:Number(n.value), user:user.value};
  const r = await fetch('/api/generate', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  const data = await r.json(); out.replaceChildren();
  if(!r.ok){ out.append(el('p','bad', data.detail || 'error')); return; }
  out.append(el('h2','',`Kept ${data.kept.length} of ${data.requested} wanted (${data.rounds} round(s), ${data.rejected.length} rejected)`));
  for(const v of data.kept){ const c=el('div','card'); c.append(el('strong','',v.hook));
    c.append(el('div','',`${v.total_seconds}s | CTA: ${v.cta} | playable: ${v.playable.mechanic}`));
    for(const s of v.scenes) c.append(el('div','',`  ${s.seconds}s  ${s.text}`)); out.append(c); }
  if(data.rejected.length){ out.append(el('h3','','Rejected'));
    for(const x of data.rejected){ const c=el('div','card bad'); c.append(el('strong','',x.variant.hook));
      for(const q of x.reasons) c.append(el('div','',`${q.rule}: ${q.message}`)); out.append(c); } }
});
</script></body></html>"""


class GenerateRequest(BaseModel):
    game: str
    genre: str = "puzzle"
    platform: str = "tiktok"
    hook_style: str = "question"
    audience: str = "casual players"
    n_variants: int = Field(5, ge=1, le=50)
    user: str = "anonymous"
    seed: int = 0


def create_app(db_path: str | None = None, backend_kind: str | None = None, out_dir: str | None = None) -> FastAPI:
    app = FastAPI(title="Ad Variant Studio")
    store = UsageStore(db_path or os.environ.get("ADSTUDIO_DB", "usage.db"))
    text = make_text_backend(backend_kind or os.environ.get("ADSTUDIO_BACKEND", "mock"))
    media = MockMediaBackend()
    out_path = Path(out_dir or os.environ.get("ADSTUDIO_OUT", "output"))

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "backend": text.name}

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        opts = "".join(f'<option>{p}</option>' for p in PLATFORMS)
        styles = "".join(f'<option>{s}</option>' for s in HOOK_STYLES)
        return PAGE.replace("__PLATFORMS__", opts).replace("__STYLES__", styles)

    @app.post("/api/generate")
    def generate(req: GenerateRequest) -> dict:
        brief = Brief(req.game, req.genre, req.platform, req.hook_style, req.audience, req.n_variants)
        try:
            result = run(brief, text, media=media, out_dir=out_path, seed=req.seed)
        except BriefError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except BackendError as exc:
            raise HTTPException(status_code=502, detail=f"text backend failed: {exc}") from exc
        store.log_run(result, user=req.user, backend=text.name)
        return result.to_dict()

    @app.get("/api/report")
    def report(synthetic: bool | None = None) -> dict:
        return store.report(synthetic=synthetic)

    return app


def app_factory() -> FastAPI:  # for `uvicorn adstudio.api:app_factory --factory`
    return create_app()
