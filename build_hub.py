import datetime as dt
import glob
import json

def main():
    summaries = []
    for path in sorted(glob.glob("strategies/*/summary.json")):
        with open(path) as f:
            summaries.append(json.load(f))

    order = {"weather": 0, "macro": 1, "cross_venue": 2}
    summaries.sort(key=lambda x: order.get(x.get("id", ""), 99))
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    cards_html = ""
    for s in summaries:
        metrics_html = "".join(
            f'<div class="m"><span class="mk">{m["label"]}</span><span class="mv">{m["value"]}</span></div>'
            for m in s.get("metrics", [])
        )
        cards_html += f"""
        <a class="node" href="{s['detail_url']}">
          <div class="node-head">
            <div>
              <div class="node-title">{s['name']}</div>
              <div class="node-sub">{s['subtitle']}</div>
            </div>
            <span class="badge" style="color:{s['status_color']};border-color:{s['status_color']}">{s['status']}</span>
          </div>
          <div class="metrics">{metrics_html}</div>
          <div class="node-foot">Updated: {s.get('last_updated','—')} <span>OPEN DASHBOARD →</span></div>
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
    margin: 0; min-height: 100vh; background: radial-gradient(circle at 50% 25%, #0c1b33 0%, #030712 72%);
    color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; overflow-x: hidden;
  }}
  header {{
    display: flex; justify-content: space-between; align-items: center; padding: 18px 28px;
    border-bottom: 1px solid rgba(56,189,248,0.18); background: rgba(3,7,18,0.7); backdrop-filter: blur(8px);
  }}
  .brand {{ font-size: 16px; font-weight: 800; letter-spacing: .16em; color: #38bdf8; }}
  .meta {{ font-size: 12px; color: #94a3b8; letter-spacing: .05em; }}
  .hero {{ position: relative; display: flex; flex-direction: column; align-items: center; padding: 16px 20px 8px; }}
  #brainCanvas {{ width: 100%; max-width: 520px; height: 300px; display: block; }}
  .hero-label {{ font-size: 11px; letter-spacing: .22em; color: #38bdf8; text-transform: uppercase; margin-top: -10px; opacity: .85; }}
  .grid {{
    max-width: 1180px; margin: 22px auto 48px; padding: 0 24px;
    display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 18px;
  }}
  .node {{
    display: flex; flex-direction: column; justify-content: space-between; text-decoration: none; color: inherit;
    background: rgba(15, 23, 42, 0.78); border: 1px solid rgba(56, 189, 248, 0.25); border-radius: 14px;
    padding: 18px; transition: transform .18s ease, border-color .18s ease, box-shadow .18s ease;
  }}
  .node:hover {{
    transform: translateY(-4px); border-color: #38bdf8;
    box-shadow: 0 0 26px rgba(56, 189, 248, 0.22);
  }}
  .node-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 14px; }}
  .node-title {{ font-size: 18px; font-weight: 700; color: #f8fafc; }}
  .node-sub {{ font-size: 12px; color: #94a3b8; margin-top: 2px; }}
  .badge {{ font-size: 10px; font-weight: 700; letter-spacing: .08em; padding: 4px 8px; border-radius: 999px; border: 1px solid; white-space: nowrap; }}
  .metrics {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }}
  .m {{ background: rgba(2, 6, 23, 0.65); border: 1px solid #1e293b; border-radius: 8px; padding: 10px; }}
  .mk {{ display: block; font-size: 10px; text-transform: uppercase; letter-spacing: .06em; color: #94a3b8; }}
  .mv {{ display: block; font-size: 17px; font-weight: 700; color: #f8fafc; margin-top: 3px; }}
  .node-foot {{ display: flex; justify-content: space-between; font-size: 11px; color: #64748b; border-top: 1px solid #1e293b; padding-top: 10px; }}
  .node-foot span {{ color: #38bdf8; font-weight: 700; }}
</style>
</head>
<body>
<header>
  <div class="brand">KALSHI BRAIN // CONTROL CENTER</div>
  <div class="meta">ACTIVE TRACKS: {len(summaries)} • BUILT {now_utc}</div>
</header>
<div class="hero">
  <canvas id="brainCanvas"></canvas>
  <div class="hero-label">NEURAL MARKET TELEMETRY • CLICK ANY NODE TO INSPECT</div>
</div>
<main class="grid">{cards_html}</main>
<script>
const c = document.getElementById("brainCanvas"), ctx = c.getContext("2d");
let W, H;
function resize() {{ W = c.width = c.clientWidth * devicePixelRatio; H = c.height = c.clientHeight * devicePixelRatio; }}
resize(); window.addEventListener("resize", resize);

// Generate 3D brain point cloud: 2 hemispheres + longitudinal fissure + cerebellum + brainstem
const pts = [];
for (let i = 0; i < 240; i++) {{
  const hemi = i % 2 === 0 ? 1 : -1;
  const u = Math.random() * Math.PI * 2, v = Math.acos(2 * Math.random() - 1);
  const r = 0.78 + 0.22 * Math.random();
  const x = hemi * (0.14 + Math.abs(Math.sin(v) * Math.cos(u)) * 0.72 * r);
  const y = Math.cos(v) * 0.62 * r - 0.12;
  const z = Math.sin(v) * Math.sin(u) * 0.92 * r;
  pts.push({{ x, y, z, color: hemi > 0 ? "#38bdf8" : "#818cf8" }});
}}
// Cerebellum
for (let i = 0; i < 45; i++) {{
  const u = Math.random() * Math.PI * 2, v = Math.acos(2 * Math.random() - 1);
  pts.push({{ x: Math.sin(v)*Math.cos(u)*0.48, y: 0.44 + Math.cos(v)*0.22, z: -0.45 + Math.sin(v)*Math.sin(u)*0.28, color: "#22d3ee" }});
}}
// Brainstem
for (let i = 0; i < 24; i++) {{
  const t = i / 24, a = Math.random() * Math.PI * 2;
  pts.push({{ x: Math.cos(a)*0.11, y: 0.42 + t*0.52, z: -0.1 + Math.sin(a)*0.11, color: "#a855f7" }});
}}

let ang = 0;
function draw() {{
  ctx.clearRect(0, 0, W, H);
  ang += 0.0065;
  const ca = Math.cos(ang), sa = Math.sin(ang), scale = Math.min(W, H) * 0.42;
  const proj = pts.map(p => {{
    const rx = p.x * ca - p.z * sa, rz = p.x * sa + p.z * ca;
    const persp = 2.6 / (2.6 - rz);
    return {{ sx: W/2 + rx * scale * persp, sy: H/2 + p.y * scale * persp, rz, persp, color: p.color }};
  }});
  ctx.lineWidth = 0.7 * devicePixelRatio;
  for (let i = 0; i < proj.length; i += 2) {{
    for (let j = i + 1; j < Math.min(i + 12, proj.length); j++) {{
      const dx = proj[i].sx - proj[j].sx, dy = proj[i].sy - proj[j].sy;
      if (dx*dx + dy*dy < (34 * devicePixelRatio) ** 2) {{
        ctx.strokeStyle = "rgba(56,189,248,0.14)";
        ctx.beginPath(); ctx.moveTo(proj[i].sx, proj[i].sy); ctx.lineTo(proj[j].sx, proj[j].sy); ctx.stroke();
      }}
    }}
  }}
  for (const p of proj) {{
    ctx.fillStyle = p.color;
    ctx.globalAlpha = Math.max(0.25, Math.min(1, (p.rz + 1.2) / 2.2));
    ctx.beginPath(); ctx.arc(p.sx, p.sy, 2.1 * devicePixelRatio * p.persp, 0, Math.PI * 2); ctx.fill();
  }}
  ctx.globalAlpha = 1;
  requestAnimationFrame(draw);
}}
draw();
</script>
</body>
</html>"""
    open("index.html", "w").write(html)
    print(f"Built Brain Control Center index.html with {len(summaries)} tracks.")

if __name__ == "__main__":
    main()
