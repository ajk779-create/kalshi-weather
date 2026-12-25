"""Control-room page shared by every track."""
import json
from html import escape

CSS = """
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(circle at 50% 0%,#0d2240 0%,#030712 65%) fixed;color:#e2e8f0;font-family:system-ui,-apple-system,sans-serif;padding:20px 28px 48px}
.topbar{display:flex;flex-wrap:wrap;gap:10px;justify-content:space-between;align-items:center;margin-bottom:20px;border-bottom:1px solid #1e293b;padding-bottom:14px}
a.back{color:var(--c);text-decoration:none;border:1px solid var(--c);padding:6px 12px;border-radius:6px;font-size:12px;font-weight:700;letter-spacing:.05em}
.title{font-size:20px;font-weight:800;letter-spacing:.14em;color:var(--c)}
.sub{font-size:12px;color:#94a3b8}
.note{font-size:13px;line-height:1.55;color:#cbd5e1;max-width:900px;margin:0 0 20px}
.warn{border-left:3px solid #f59e0b;padding:8px 12px;color:#fde68a;font-size:13px;margin:0 0 20px;background:rgba(245,158,11,.08)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:20px}
.kpi{background:rgba(15,23,42,.82);border:1px solid #1e3a5f;border-radius:12px;padding:14px}
.kpi .k{font-size:10px;text-transform:uppercase;letter-spacing:.08em;color:#94a3b8}
.kpi .v{font-size:22px;font-weight:800;color:var(--c);margin-top:4px}
.panel{background:rgba(10,18,36,.86);border:1px solid #1e3a5f;border-radius:14px;padding:16px;margin-bottom:18px;overflow:auto;max-height:480px}
.panel h3{margin:0 0 10px;font-size:13px;letter-spacing:.1em;text-transform:uppercase;color:#f8fafc}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{padding:8px 10px;border-bottom:1px solid #1e293b;text-align:left;font-variant-numeric:tabular-nums}
th{color:#94a3b8;font-size:10px;text-transform:uppercase;letter-spacing:.06em;position:sticky;top:-16px;background:#0b152b}
.pos{color:#22c55e;font-weight:700}.neg{color:#ef4444;font-weight:700}.dim{color:#94a3b8}
"""


def cents(p):
    return f"{p * 100:.1f}¢" if p == p else "—"


def money(v, places=2):
    if v != v:
        return "—"
    cls = "pos" if v > 0 else "neg" if v < 0 else "dim"
    return Html(f"<span class='{cls}'>{'-' if v < 0 else '+'}${abs(v):.{places}f}</span>")


class Html(str):
    """Markup built here. Everything else, such as market titles, is escaped."""


def cell(v):
    return v if isinstance(v, Html) else escape(str(v))


def table(head, rows, empty):
    if not rows:
        return f"<p class='dim'>{escape(empty)}</p>"
    return ("<table><thead><tr>" + "".join(f"<th>{escape(h)}</th>" for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{cell(c)}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>")


def ledger_table(df, limit=60):
    rows = [(r.opened_utc[:16].replace("T", " "), r.strategy, r.title[:60], r.side, r.kind, cents(r.price), cents(r.fair),
             r.status, cents(r.mark), money(r.pnl if r.status == "SETTLED" else r.mtm_pnl, 3), r.note[:60])
            for r in df.sort_values("opened_utc", ascending=False).head(limit).itertuples()]
    return table(["Opened (UTC)", "Strategy", "Contract", "Side", "Order", "Price", "Fair", "Status", "Sell price", "P&L", "Note"],
                 rows, "No trades yet.")


def write(path, title, color, updated, note, kpis, panels, warnings=()):
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><style>:root{{--c:{color}}}{CSS}</style></head><body>
<div class="topbar"><a class="back" href="../index.html">← BRAIN CONTROL CENTER</a><div class="title">{escape(title.upper())}</div><div class="sub">UPDATED {updated}</div></div>
{''.join(f'<p class="warn">{escape(w)}</p>' for w in warnings)}<p class="note">{escape(note)}</p>
<div class="kpis">{''.join(f'<div class="kpi"><div class="k">{escape(k)}</div><div class="v">{cell(v)}</div></div>' for k, v in kpis)}</div>
{''.join(f'<div class="panel"><h3>{escape(h)}</h3>{body}</div>' for h, body in panels)}
</body></html>"""
    with open(path, "w") as f:
        f.write(html)


def summary(path, **kw):
    with open(path, "w") as f:
        json.dump(kw, f, indent=2)


MIN_EVENTS = 30  # a few small wins in a row give a high t before the first big loss has had a chance to show


def record(st):
    if st["events"] < MIN_EVENTS:
        t = f"too few ({st['events']} of {MIN_EVENTS})"
    else:
        t = f"{st['t']:+.1f}" if st["t"] == st["t"] else "n/a"
    return [("Open / settled", f"{st['open']} / {st['settled']}"), ("Record", f"{st['wins']}W-{st['losses']}L"),
            ("Realized P&L", f"{'-' if st['realized'] < 0 else '+'}${abs(st['realized']):.2f}"), ("Evidence (t, needs 2+)", t)]
