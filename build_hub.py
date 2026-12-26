import datetime as dt
import glob
import json
from html import escape

ORDER = ["fuel", "cross_venue", "weather", "macro"]  # strategies with evidence first


def main():
    summaries = []
    for path in sorted(glob.glob("strategies/*/summary.json")):
        with open(path) as f:
            summaries.append(json.load(f))

    summaries.sort(key=lambda x: ORDER.index(x["id"]) if x.get("id") in ORDER else 99)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    pos_classes = ["pos-tl", "pos-tr", "pos-bl", "pos-br", "pos-bc"] if len(summaries) > 3 else ["pos-tl", "pos-tr", "pos-bc"]
    cards_html = ""
    for idx, s in enumerate(summaries):
        pcls = pos_classes[idx] if idx < len(pos_classes) else "pos-extra"
        metrics_html = "".join(
            f'<div class="m"><span class="mk">{escape(m["label"])}</span><span class="mv">{escape(m["value"])}</span></div>'
            for m in s.get("metrics", [])
        )
        cards_html += f"""
        <a class="node {pcls}" data-color="{s['status_color']}" href="{s['detail_url']}">
          <div class="node-head">
            <div>
              <div class="node-title">{s['name']}</div>
              <div class="node-sub">{s['subtitle']}</div>
            </div>
            <span class="badge" style="color:{s['status_color']};border-color:{s['status_color']}">{s['status']}</span>
          </div>
          <div class="metrics">{metrics_html}</div>
          <div class="node-foot">Updated: {s.get('last_updated','—')} <span>ENTER NODE →</span></div>
        </a>"""

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>KALSHI BRAIN — Control Center</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh;
    background: radial-gradient(circle at 50% 48%, #0d2240 0%, #050c1a 52%, #02050b 100%);
    color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; overflow-x: hidden;
  }}
  header {{
    position: relative; z-index: 20;
    display: flex; justify-content: space-between; align-items: center; padding: 14px 28px;
    border-bottom: 1px solid rgba(56,189,248,0.22); background: rgba(2,6,18,0.78); backdrop-filter: blur(10px);
  }}
  .brand {{ font-size: 16px; font-weight: 800; letter-spacing: .18em; color: #38bdf8; text-shadow: 0 0 14px rgba(56,189,248,0.5); }}
  .meta {{ font-size: 12px; color: #94a3b8; letter-spacing: .06em; }}

  .stage {{
    position: relative; width: 100%; max-width: 1380px; min-height: 760px;
    margin: 0 auto; padding: 24px; display: flex; align-items: center; justify-content: center;
  }}
  #linkCanvas {{
    position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; z-index: 2;
  }}
  .brain-core {{ margin-top: -130px;
    position: relative; z-index: 5; display: flex; flex-direction: column; align-items: center; justify-content: center;
    pointer-events: none;
  }}
  #brainCanvas {{
    width: 520px; height: 420px; display: block;
    filter: drop-shadow(0 0 28px rgba(56,189,248,0.35));
  }}
  .core-tag {{
    margin-top: -36px; font-size: 11px; font-weight: 700; letter-spacing: .24em;
    color: #38bdf8; text-transform: uppercase; text-shadow: 0 0 12px rgba(56,189,248,0.7);
  }}

  .node {{
    position: absolute; z-index: 10; width: 320px;
    display: flex; flex-direction: column; justify-content: space-between; text-decoration: none; color: inherit;
    background: rgba(10, 18, 36, 0.86); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 14px;
    padding: 16px; backdrop-filter: blur(10px);
    box-shadow: 0 0 22px rgba(2, 6, 23, 0.8), inset 0 0 18px rgba(56,189,248,0.06);
    transition: transform .2s ease, border-color .2s ease, box-shadow .2s ease;
  }}
  .node:hover {{
    transform: scale(1.03); border-color: #38bdf8;
    box-shadow: 0 0 32px rgba(56, 189, 248, 0.32), inset 0 0 22px rgba(56,189,248,0.12);
  }}
  .pos-tl {{ top: 36px; left: 36px; }}
  .pos-tr {{ top: 36px; right: 36px; }}
  .pos-bl {{ bottom: 24px; left: 36px; }}
  .pos-br {{ bottom: 24px; right: 36px; }}
  .pos-bc {{ bottom: 24px; left: 50%; transform: translateX(-50%); width: 350px; }}
  .pos-bc:hover {{ transform: translateX(-50%) scale(1.03); }}

  .node-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 12px; }}
  .node-title {{ font-size: 17px; font-weight: 700; color: #f8fafc; }}
  .node-sub {{ font-size: 11px; color: #94a3b8; margin-top: 2px; }}
  .badge {{ font-size: 10px; font-weight: 700; letter-spacing: .08em; padding: 3px 8px; border-radius: 999px; border: 1px solid; white-space: nowrap; }}
  .metrics {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 12px; }}
  .m {{ background: rgba(2, 6, 23, 0.72); border: 1px solid #1e293b; border-radius: 8px; padding: 8px 10px; }}
  .mk {{ display: block; font-size: 10px; text-transform: uppercase; letter-spacing: .06em; color: #94a3b8; }}
  .mv {{ display: block; font-size: 16px; font-weight: 700; color: #f8fafc; margin-top: 2px; }}
  .node-foot {{ display: flex; justify-content: space-between; font-size: 11px; color: #64748b; border-top: 1px solid #1e293b; padding-top: 8px; }}
  .node-foot span {{ color: #38bdf8; font-weight: 700; }}

  @media (max-width: 1080px) {{
    .stage {{ flex-direction: column; min-height: auto; gap: 18px; padding: 16px; }}
    #brainCanvas {{ width: 360px; height: 290px; }}
    .node, .pos-tl, .pos-tr, .pos-bl, .pos-br, .pos-bc {{ position: relative; top: auto; left: auto; right: auto; bottom: auto; transform: none; width: 100%; max-width: 440px; }}
    .pos-bc:hover {{ transform: scale(1.02); }}
    #linkCanvas {{ display: none; }}
  }}
</style>
</head>
<body>
<header>
  <div class="brand">KALSHI BRAIN // CONTROL CENTER</div>
  <div class="meta">ACTIVE NODES: {sum(s["status"] != "RETIRED" for s in summaries)} • LIVE NEURAL FEED • {now_utc}</div>
</header>
<div class="stage" id="stage">
  <canvas id="linkCanvas"></canvas>
  <div class="brain-core" id="brainCore">
    <canvas id="brainCanvas"></canvas>
    
  </div>
  {cards_html}
</div>
<script>
const c = document.getElementById("brainCanvas"), ctx = c.getContext("2d");
const lc = document.getElementById("linkCanvas"), lctx = lc.getContext("2d");
const stage = document.getElementById("stage");
let W, H, LW, LH;

function resize() {{
  W = c.width = c.clientWidth * devicePixelRatio;
  H = c.height = c.clientHeight * devicePixelRatio;
  LW = lc.width = stage.clientWidth * devicePixelRatio;
  LH = lc.height = stage.clientHeight * devicePixelRatio;
}}
resize();
window.addEventListener("resize", resize);

const pts = [];
for (let i = 0; i < 340; i++) {{
  const hemi = i % 2 === 0 ? 1 : -1;
  const u = Math.random() * Math.PI * 2, v = Math.acos(2 * Math.random() - 1);
  const r = 0.76 + 0.24 * Math.random();
  const x = hemi * (0.14 + Math.abs(Math.sin(v) * Math.cos(u)) * 0.76 * r);
  const y = Math.cos(v) * 0.66 * r - 0.12;
  const z = Math.sin(v) * Math.sin(u) * 0.96 * r;
  pts.push({{ x, y, z, color: hemi > 0 ? "#38bdf8" : "#818cf8" }});
}}
for (let i = 0; i < 60; i++) {{
  const u = Math.random() * Math.PI * 2, v = Math.acos(2 * Math.random() - 1);
  pts.push({{ x: Math.sin(v)*Math.cos(u)*0.50, y: 0.46 + Math.cos(v)*0.22, z: -0.46 + Math.sin(v)*Math.sin(u)*0.30, color: "#22d3ee" }});
}}
for (let i = 0; i < 32; i++) {{
  const t = i / 32, a = Math.random() * Math.PI * 2;
  pts.push({{ x: Math.cos(a)*0.12, y: 0.44 + t*0.56, z: -0.1 + Math.sin(a)*0.12, color: "#a855f7" }});
}}

let ang = 0, tick = 0;
function drawLinks() {{
  lctx.clearRect(0, 0, LW, LH);
  const sRect = stage.getBoundingClientRect();
  const bRect = c.getBoundingClientRect();
  const bx = (bRect.left - sRect.left + bRect.width / 2) * devicePixelRatio;
  const by = (bRect.top - sRect.top + bRect.height / 2) * devicePixelRatio;

  const nodes = document.querySelectorAll(".node");
  nodes.forEach((el, idx) => {{
    const r = el.getBoundingClientRect();
    const nx = (r.left - sRect.left + r.width / 2) * devicePixelRatio;
    const ny = (r.top - sRect.top + r.height / 2) * devicePixelRatio;
    const col = el.dataset.color || "#38bdf8";

    const cx = (nx + bx) / 2 + (idx === 0 ? 40 : idx === 1 ? -40 : 0) * devicePixelRatio;
    const cy = (ny + by) / 2 + (idx === 2 ? -20 : 30) * devicePixelRatio;

    lctx.save();
    lctx.strokeStyle = col;
    lctx.globalAlpha = 0.28;
    lctx.lineWidth = 2 * devicePixelRatio;
    lctx.shadowColor = col;
    lctx.shadowBlur = 12 * devicePixelRatio;
    lctx.beginPath();
    lctx.moveTo(nx, ny);
    lctx.quadraticCurveTo(cx, cy, bx, by);
    lctx.stroke();

    for (let k = 0; k < 3; k++) {{
      const t = ((tick * 0.008) + k / 3 + idx * 0.17) % 1;
      const inv = 1 - t;
      const px = inv * inv * nx + 2 * inv * t * cx + t * t * bx;
      const py = inv * inv * ny + 2 * inv * t * cy + t * t * by;
      lctx.globalAlpha = Math.sin(t * Math.PI);
      lctx.fillStyle = "#ffffff";
      lctx.shadowColor = col;
      lctx.shadowBlur = 16 * devicePixelRatio;
      lctx.beginPath();
      lctx.arc(px, py, 3.6 * devicePixelRatio, 0, Math.PI * 2);
      lctx.fill();
    }}
    lctx.restore();
  }});
}}

function draw() {{
  ctx.clearRect(0, 0, W, H);
  ang += 0.0055;
  tick += 1;

  const grd = ctx.createRadialGradient(W/2, H/2, 10, W/2, H/2, W * 0.42);
  grd.addColorStop(0, "rgba(56,189,248,0.16)");
  grd.addColorStop(1, "rgba(56,189,248,0)");
  ctx.fillStyle = grd;
  ctx.fillRect(0, 0, W, H);

  const ca = Math.cos(ang), sa = Math.sin(ang), scale = Math.min(W, H) * 0.44;
  const proj = pts.map(p => {{
    const rx = p.x * ca - p.z * sa, rz = p.x * sa + p.z * ca;
    const persp = 2.6 / (2.6 - rz);
    return {{ sx: W/2 + rx * scale * persp, sy: H/2 + p.y * scale * persp, rz, persp, color: p.color }};
  }});

  ctx.lineWidth = 0.75 * devicePixelRatio;
  for (let i = 0; i < proj.length; i += 2) {{
    for (let j = i + 1; j < Math.min(i + 14, proj.length); j++) {{
      const dx = proj[i].sx - proj[j].sx, dy = proj[i].sy - proj[j].sy;
      if (dx*dx + dy*dy < (36 * devicePixelRatio) ** 2) {{
        ctx.strokeStyle = "rgba(56,189,248,0.16)";
        ctx.beginPath(); ctx.moveTo(proj[i].sx, proj[i].sy); ctx.lineTo(proj[j].sx, proj[j].sy); ctx.stroke();
      }}
    }}
  }}
  for (const p of proj) {{
    ctx.fillStyle = p.color;
    ctx.globalAlpha = Math.max(0.25, Math.min(1, (p.rz + 1.2) / 2.2));
    ctx.beginPath(); ctx.arc(p.sx, p.sy, 2.2 * devicePixelRatio * p.persp, 0, Math.PI * 2); ctx.fill();
  }}
  ctx.globalAlpha = 1;

  if (window.innerWidth > 1080) drawLinks();
  requestAnimationFrame(draw);
}}
draw();
</script>
</body>
</html>"""
    open("index.html", "w").write(html)
    print(f"Built upgraded Brain Control Center index.html with {len(summaries)} orbiting tracks.")

if __name__ == "__main__":
    main()
