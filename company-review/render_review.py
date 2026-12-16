#!/usr/bin/env python3
"""Render a validated review.json as one self-contained Hebrew HTML page (right to left, inline CSS and SVG, no network).

Usage:  python render_review.py review.json OUT.html
Run validate_review.py first; this script refuses to draw a file that does not validate.
Standard library only. Free text is taken from the *_he fields (text_he, fact_he, interpretation_he, risk_he, text of narrative items).
"""
import html, json, os, sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import brand_assets as B
import validate_review as V

BLUE, ORANGE, GRAY, NAVY, RED = '#2f5fd0', '#e0701b', '#8a93a6', '#092473', '#db1222'
DISCLAIMER = ('הסקירה נועדה למידע בלבד, מבוססת על מקורות ציבוריים ועלולה להכיל טעויות או להיות לא עדכנית. '
              'אינה ייעוץ השקעות ואינה תחליף לייעוץ מקצועי. יש לבדוק את הנתונים במקורות הרשמיים.')
ROWS = [('revenue', 'הכנסות', 1), ('operating_income', 'רווח (הפסד) תפעולי', 1), ('net_income', 'רווח (הפסד) נקי', 1),
        ('eps_diluted', 'רווח (הפסד) למניה, דולר', 2), ('diluted_shares', 'מניות מדוללות, מיליונים', 1),
        ('operating_cash_flow', 'תזרים מפעילות שוטפת', 1), ('capex', 'השקעות הוניות', 1),
        ('free_cash_flow', 'תזרים חופשי', 1), ('cash', 'מזומן ושווי מזומן', 1), ('debt', 'חוב', 1)]
e = html.escape


def ltr(s): return f'<bdi>{e(str(s))}</bdi>'
def num(x): return e(f'{x:g}')  # a number the validator has already checked; escaped anyway
def money(v, d=1): return f'{v:,.{d}f}'
def big(musd): return f'${musd/1000:,.1f}B' if abs(musd) >= 1000 else f'${musd:,.0f}M'
def dmy(s): return datetime.strptime(s, '%Y-%m-%d').strftime('%d.%m.%Y')
def he(d, key): return d.get(key + '_he') or d.get(key) or ''


class Page:
    def __init__(self, r):
        self.r = r
        self.src = {s['id']: s for s in r['sources']}
        self.order = {s['id']: i + 1 for i, s in enumerate(r['sources'])}
        self.fig = {(f['key'], f['period']): f for f in r['figures']}
        self.der = {(d['key'], d['period']): d for d in r.get('derived') or []}
        self.gap = {(m['key'], m.get('period')): m for m in r.get('missing') or []}
        self.co = r['company']; self.Y = self.co['fiscal_years']; self.Q = self.co['quarters']

    def n(self, sid): return f'<sup><a href="#s{self.order[sid]}">[{self.order[sid]}]</a></sup>' if sid in self.order else ''

    def val(self, key, period):
        if key == 'free_cash_flow':
            d = self.der.get(('free_cash_flow', period))
            if d: return d['value']
            o, c = self.fig.get(('operating_cash_flow', period)), self.fig.get(('capex', period))
            return o['value'] - c['value'] if o and c else None
        f = self.fig.get((key, period)); return f['value'] if f else None

    def ref_src(self, ref):
        kind, _, rest = ref.partition(':')
        if kind == 'figure': return self.fig[tuple(rest.split('/', 1))]['source']
        if kind == 'event': return next(x['source'] for x in self.r['events'] if x['date'] == rest)
        if kind == 'price': return self.r['price']['source']
        if kind == 'analysts': return self.r['analysts']['source']
        if kind == 'market': return self.r['price']['source']
        return None  # derived: computed from figures, no single source

    def cite(self, refs):
        ids = []
        for ref in refs:
            s = self.ref_src(ref)
            if s and s not in ids: ids.append(s)
        return ''.join(self.n(s) for s in ids)

    def cell(self, key, period, d=1):
        v = self.val(key, period)
        if v is None:
            return '<td class="ltr na" title="לא נמצא שורה בדוחות שנבדקו">לא נמצא</td>' if key == 'debt' else '<td class="ltr na">לא נמצא</td>'
        f = self.fig.get((key, period)); tip = ''
        if f: s = self.src[f['source']]; tip = f' data-tip="{e(s["title"])} ({e(s["date"])}): {e(f["quote"][:160])}" tabindex="0"'
        txt = money(v, d) if v >= 0 else f'({money(-v, d)})'
        return f'<td class="ltr"{tip}>{txt}</td>'

    def table(self, periods, label):
        periods = list(reversed(periods))  # right to left: the newest period sits next to the row labels
        h = ''.join(f'<th class="ltr">{e(p)}</th>' for p in periods)
        rows = ''.join(f'<tr><td>{n}</td>' + ''.join(self.cell(k, p, d) for p in periods) + '</tr>' for k, n, d in ROWS)
        return f'<div class="tbl-scroll"><table><tr><th>{label}</th>{h}</tr>{rows}</table></div>'

    # ---- charts ----
    def bars(self, title, sub, labels, vals, color, note):
        W, H, L, R, T, Bm = 360, 220, 34, 8, 20, 28
        hi = max(vals + [0]) * 1.2 or 1; lo = min(0, min(vals) * 1.3)
        n = len(vals); bw = (W - L - R) / n; Y = lambda v: T + (H - T - Bm) * (1 - (v - lo) / (hi - lo)); z = Y(0)
        s = f'<line x1="{L}" x2="{W-R}" y1="{z:.1f}" y2="{z:.1f}" class="axis"/>'
        for i, v in enumerate(vals):
            x = L + i * bw + 8; w = bw - 16; y = min(Y(v), z); h = abs(Y(v) - z)
            s += f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{max(h,1):.1f}" rx="3" fill="{color}" data-tip="{e(labels[i])}: {money(v)}" tabindex="0"/>'
            s += f'<text x="{x+w/2:.1f}" y="{(y-5 if v>=0 else y+h+13):.1f}" class="lbl" text-anchor="middle">{money(v, 0 if abs(v) >= 20 else 1)}</text>'
            s += f'<text x="{x+w/2:.1f}" y="{H-8}" class="ax" text-anchor="middle">{e(labels[i])}</text>'
        tbl = '<tr>' + ''.join(f'<th>{e(l)}</th>' for l in labels) + '</tr><tr>' + ''.join(f'<td>{money(v)}</td>' for v in vals) + '</tr>'
        return (f'<figure class="chart sm"><figcaption><b>{e(title)}</b><span>{e(sub)}</span></figcaption><svg viewBox="0 0 {W} {H}" role="img" aria-label="{e(title)}" class="ltr">{s}</svg>'
                f'<details><summary>הצגה כטבלה</summary><table class="mini ltr">{tbl}</table></details><p class="cap">{note}</p></figure>')

    def margin_chart(self, title, sub, labels, vals, note):
        W, H, L, R, T, Bm = 360, 220, 40, 20, 20, 28
        lo, hi = min(vals + [0]) - 5, max(vals + [0]) + 5; n = len(vals)
        X = lambda i: L + (W - L - R) * i / (n - 1); Y = lambda v: T + (H - T - Bm) * (1 - (v - lo) / (hi - lo))
        s = f'<line x1="{L}" x2="{W-R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" class="axis"/><text x="{L-6}" y="{Y(0)+4:.1f}" class="ax" text-anchor="end">0%</text>'
        s += f'<polyline fill="none" stroke="{BLUE}" stroke-width="2.2" points="{" ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))}"/>'
        for i, v in enumerate(vals):
            s += f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="3.4" fill="{BLUE}" stroke="#fff" stroke-width="2" data-tip="{e(labels[i])}: {v:.1f}%" tabindex="0"/>'
            s += f'<text x="{X(i):.1f}" y="{Y(v)-9:.1f}" class="lbl" text-anchor="middle">{v:.1f}%</text><text x="{X(i):.1f}" y="{H-8}" class="ax" text-anchor="middle">{e(labels[i])}</text>'
        tbl = '<tr>' + ''.join(f'<th>{e(l)}</th>' for l in labels) + '</tr><tr>' + ''.join(f'<td>{v:.1f}%</td>' for v in vals) + '</tr>'
        return (f'<figure class="chart sm"><figcaption><b>{e(title)}</b><span>{e(sub)}</span></figcaption><svg viewBox="0 0 {W} {H}" role="img" aria-label="{e(title)}" class="ltr">{s}</svg>'
                f'<details><summary>הצגה כטבלה</summary><table class="mini ltr">{tbl}</table></details><p class="cap">{note}</p></figure>')

    def analyst_chart(self):
        a = self.r.get('analysts')
        if not a or not all(k in a for k in ('target_low', 'target_median', 'target_high')): return ''
        price = self.r['price']['value']; lo, md, hi = a['target_low'], a['target_median'], a['target_high']
        a0, a1 = min(lo, price) * 0.9, max(hi, price) * 1.08; X = lambda v: 40 + 680 * (v - a0) / (a1 - a0)
        s = f'<line x1="{X(lo):.1f}" x2="{X(hi):.1f}" y1="52" y2="52" stroke="{GRAY}" stroke-width="10" stroke-linecap="round" opacity=".45"/>'
        s += f'<circle cx="{X(md):.1f}" cy="52" r="7" fill="{NAVY}"/><text x="{X(md):.1f}" y="30" class="lbl" text-anchor="middle">חציון {md:g}</text>'
        s += f'<text x="{X(lo):.1f}" y="82" class="ax" text-anchor="middle">נמוך {lo:g}</text><text x="{X(hi):.1f}" y="82" class="ax" text-anchor="middle">גבוה {hi:g}</text>'
        s += f'<line x1="{X(price):.1f}" x2="{X(price):.1f}" y1="34" y2="70" stroke="{BLUE}" stroke-width="2.4"/><text x="{X(price):.1f}" y="100" class="lbl" fill="{BLUE}" text-anchor="middle">מחיר נוכחי {price:g}</text>'
        gap = 100 * (price / md - 1)
        head = f'המחיר הנוכחי {"נמוך" if gap < 0 else "גבוה"} ב-{abs(gap):.0f}% מחציון יעדי האנליסטים'
        dist = ''
        if all(k in a for k in ('buy', 'hold', 'sell')) and a['buy'] + a['hold'] + a['sell']:
            segs = [(a['buy'], BLUE, f"{num(a['buy'])} קנייה"), (a['hold'], GRAY, f"{num(a['hold'])} החזקה"), (a['sell'], ORANGE, f"{num(a['sell'])} מכירה")]
            dist = '<div class="dist">' + ''.join(f'<i style="flex:{n};background:{c}">{t if n >= 2 else ""}</i>' for n, c, t in segs if n) + '</div>'
            dist += f'<p class="cap">התפלגות דירוגי האנליסטים: {num(a["buy"])} קנייה, {num(a["hold"])} החזקה, {num(a["sell"])} מכירה (דירוגי האנליסטים, לא של החברה הזו).{self.n(a["source"])}</p>'
        return (f'<figure class="chart"><figcaption><b>{head}</b><span>טווח יעדי המחיר של {num(a["count"]) if "count" in a else ""} אנליסטים, דולר.</span></figcaption>'
                f'<svg viewBox="0 0 760 120" role="img" aria-label="טווח יעדי מחיר" class="ltr">{s}</svg>{dist}</figure>')

    def range52(self):
        m = self.r.get('market') or {}
        if not all(k in m for k in ('low_52w', 'high_52w')): return ''
        lo, hi, p = m['low_52w'], m['high_52w'], self.r['price']['value']; pct = max(0, min(100, (p - lo) / (hi - lo) * 100))
        return (f'<p>טווח 52 שבועות: המחיר נמצא ב-{pct:.0f}% מהדרך מהשפל לשיא.{self.n(self.r["price"]["source"])}</p>'
                f'<div class="r52"><span>{num(lo)}</span><div class="bar"><b style="left:{pct:.0f}%"></b></div><span>{num(hi)}</span></div>')

    def price_chart(self):
        h = self.r.get('price_history')
        if not h or len(h.get('close', [])) < 30: return ''
        dates, ys = h['dates'], h['close']; bench = h.get('benchmark') or []
        base = ys[0]; ys = [100 * y / base for y in ys]; bs = [100 * y / bench[0] for y in bench] if bench else []
        W, H, L, R, T, Bm = 760, 320, 46, 96, 18, 30; n = len(ys)
        allv = ys + bs; lo, hi = min(allv) - 4, max(allv) + 4
        X = lambda i: L + (W - L - R) * i / (n - 1); Y = lambda v: T + (H - T - Bm) * (1 - (v - lo) / (hi - lo))
        g = ''.join(f'<line x1="{L}" x2="{W-R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/><text x="{L-8}" y="{Y(v)+4:.1f}" class="ax" text-anchor="end">{v}</text>' for v in range(int(lo // 20 + 1) * 20, int(hi), 20))
        g += ''.join(f'<text x="{X(i):.1f}" y="{H-8}" class="ax" text-anchor="middle">{e(dates[i][5:7])}/{e(dates[i][2:4])}</text>' for i in range(0, n, max(1, n // 6)))
        s = g
        if bs: s += f'<polyline points="{" ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(bs))}" fill="none" stroke="{GRAY}" stroke-width="1.6" stroke-dasharray="5 4"/>'
        s += f'<polyline points="{" ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(ys))}" fill="none" stroke="{BLUE}" stroke-width="2.4"/>'
        s += f'<text x="{X(n-1)+8:.1f}" y="{Y(ys[-1])+4:.1f}" class="lbl" fill="{BLUE}">{e(self.co["ticker"])} {ys[-1]:.0f}</text>'
        cmp = f', לעומת {bs[-1]-100:+.0f}% ב{e(h.get("benchmark_name", "מדד השוואה"))}' if bs else ''
        return (f'<figure class="chart"><figcaption><b>{e(self.co["ticker"])} {ys[-1]-100:+.0f}% בשנה{cmp}</b><span>ביצועים יחסיים, בסיס 100 לפני שנה.{self.n(h.get("source", ""))}</span></figcaption>'
                f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="גרף מחיר" class="ltr">{s}</svg></figure>')

    # ---- sections ----
    def build(self):
        r, co, p = self.r, self.co, self.r['price']
        ttm = lambda k: sum(self.val(k, q) for q in self.Q)
        fy = lambda k, y: self.val(k, y)
        growth = 100 * (fy('revenue', self.Y[-1]) / fy('revenue', self.Y[-2]) - 1)
        fcf_ttm = sum(self.val('free_cash_flow', q) for q in self.Q)
        yld = self.der.get(('fcf_yield_pct', 'TTM to ' + self.Q[-1]))
        mc = r['market']['market_cap_musd']
        kp = [(f'${p["value"]:,.2f}', f'מחיר סגירה, {dmy(p["date"])}'), (big(mc), 'שווי שוק'),
              (f'${fy("revenue", self.Y[-1]):,.0f}M', f'הכנסות {self.Y[-1]} ({growth:+.0f}%)'), (f'${ttm("revenue"):,.0f}M', '12 חודשים אחרונים, הכנסות'),
              (f'${fcf_ttm:,.0f}M', '12 חודשים אחרונים, תזרים חופשי'), (f'{yld["value"]:.1f}%' if yld else 'לא נמצא', 'תשואת תזרים חופשי')]
        kpis = ''.join(f'<div class="kpi"><b class="ltr">{e(a)}</b><span>{e(b)}</span></div>' for a, b in kp)
        thesis = ''.join(f'<li>{e(i["text"])}{self.cite(i["refs"])}</li>' for i in r['narrative']['thesis'])
        events = ''.join(
            f'<tr><td class="ltr">{dmy(x["date"])}</td><td>{e(he(x, "fact"))}{self.n(x["source"])}'
            + (f'<br><small>הערכה (דעת המקור): {e(he(x, "interpretation"))}</small>' if he(x, 'interpretation') else '') + '</td></tr>' for x in r['events'])
        risks = ''.join(f'<li>{e(he(x, "risk"))}{self.n(x["source"])}</li>' for x in r.get('risks') or [])
        sp = lambda items: ''.join(f'<li>{e(i["text"])}{self.cite(i["refs"])}</li>' for i in items)
        qlab = self.Q
        rev = [self.val('revenue', q) for q in qlab]; opm = [100 * self.val('operating_income', q) / self.val('revenue', q) for q in qlab]
        fcfq = [self.val('free_cash_flow', q) for q in qlab]
        srcs = ''.join(f'<li id="s{i+1}"><a href="{e(s["url"])}" rel="noopener">{e(s["title"])}</a>, {e(s["publisher"])}, {dmy(s["date"])}'
                       + ('<span class="badge">מקור ראשי</span>' if s.get('primary') else '') + '</li>' for i, s in enumerate(r['sources']))
        limits = ''.join(f'<li>{e(x)}</li>' for x in r.get('limits_he') or [])
        biz = r.get('business') or {}
        nav = [('biz', 'העסק'), ('now', 'מה קורה עכשיו'), ('fin', 'דוחות כספיים'), ('val', 'שווי ואנליסטים'), ('risk', 'סיכונים'), ('scen', 'תרחישים'), ('src', 'מקורות')]
        asof = dmy(co['as_of'])
        price_chart = self.price_chart()
        return f'''<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>סקירת חברה: {e(co["name"])}</title><style>{CSS}</style></head><body>
<header class="mast"><div><img alt="אינטראקטיב ישראל" src="data:image/png;base64,{B.LOGO_PNG}"><span class="tag">סקירת חברה · נכון ל-{asof}</span></div></header>
<div class="wrap"><div class="hero"><h1>{e(co["name"])}<span class="tk ltr">{e(co["ticker"])} · {e(co["exchange"])}</span></h1>
<div class="kpis">{kpis}</div><ul class="thesis">{thesis}</ul>{price_chart}</div>
<main>
<section id="biz"><h2>העסק</h2><p>{e(he(biz, "text"))}{self.n(biz.get("source", ""))}</p></section>
<section id="now"><h2>מה קורה בחברה ולמה המניה זזה</h2><div class="tbl-scroll"><table><tr><th>תאריך</th><th>עובדה והערכה</th></tr>{events}</table></div></section>
<section id="fin"><h2>ניתוח דוחות כספיים</h2><div class="pair">
{self.bars("הכנסות ברבעון", "מיליוני דולר", qlab, rev, BLUE, "דוחות רבעוניים (8-K).")}
{self.margin_chart("שולי רווח תפעולי", "אחוז מההכנסות, חישוב: רווח תפעולי חלקי הכנסות", qlab, opm, "חישוב עצמי מהנתונים בטבלה.")}
{self.bars("תזרים חופשי ברבעון", "מיליוני דולר, תזרים תפעולי פחות השקעות הוניות", qlab, fcfq, BLUE, "חישוב עצמי מהנתונים בטבלה.")}</div>
<h3>שלוש שנות כספים</h3>{self.table(self.Y, "מיליוני דולר")}<h3>ארבעה רבעונים אחרונים</h3>{self.table(self.Q, "מיליוני דולר")}
<p><small>רחף מעל מספר כדי לראות את המקור והציטוט. "לא נמצא" מסמן נתון שלא אותר בשני מקורות. סוגריים מסמנים הפסד או הוצאה.</small></p></section>
<section id="val"><h2>שווי ואנליסטים</h2><p>תשואת התזרים החופשי ב-12 החודשים האחרונים היא {f"{yld['value']:.1f}%" if yld else "לא נמצא"} משווי השוק. מכפיל רווח אינו מחושב, כי הרווח לפי GAAP שלילי או קרוב לאפס ברבעונים האחרונים.</p>{self.range52()}{self.analyst_chart()}</section>
<section id="risk"><h2>סיכונים</h2><ul>{risks}</ul><p><small>הסיכונים הם הכותרות הראשונות בדוח השנתי של החברה, ולא דירוג שלה.</small></p></section>
<section id="scen"><h2>תרחיש חיובי ותרחיש שלילי</h2><div class="sbs"><div><h3>תרחיש חיובי</h3><ul>{sp(r["narrative"]["bull"])}</ul></div><div><h3>תרחיש שלילי</h3><ul>{sp(r["narrative"]["bear"])}</ul></div></div>
<h3>מה כדאי לעקוב אחריו</h3><ul>{sp(r["narrative"]["watch"])}</ul></section>
<section id="src"><h2>מקורות ומגבלות</h2><ol class="src">{srcs}</ol>{f"<h3>מה לא נמצא או לא אומת</h3><ul>{limits}</ul>" if limits else ""}
<p class="disc">{DISCLAIMER}<br><span class="ltr">company-review · {e(co["ticker"])} · {asof}</span></p></section></main>
<aside><h3>נתוני מפתח</h3><dl><dt>שווי שוק</dt><dd class="ltr">{big(mc)}</dd><dt>טווח 52 שבועות</dt><dd class="ltr">{num(r["market"]["low_52w"]) if "low_52w" in r["market"] else ""} – {num(r["market"]["high_52w"]) if "high_52w" in r["market"] else ""}</dd></dl>
<nav aria-label="ניווט בעמוד">{"".join(f'<a href="#{i}">{t}</a>' for i, t in nav)}</nav></aside></div><div id="tip" role="status"></div><script>{JS}</script></body></html>'''


CSS = f'''
@font-face{{font-family:Assistant;font-weight:400;src:url(data:font/woff2;base64,{B.ASSISTANT_HE_400}) format("woff2");unicode-range:U+0590-05FF,U+FB1D-FB4F}}
@font-face{{font-family:Assistant;font-weight:700;src:url(data:font/woff2;base64,{B.ASSISTANT_HE_700}) format("woff2");unicode-range:U+0590-05FF,U+FB1D-FB4F}}
@font-face{{font-family:Assistant;font-weight:400;src:url(data:font/woff2;base64,{B.ASSISTANT_LA_400}) format("woff2");unicode-range:U+0000-00FF,U+2000-206F,U+25A0-25FF}}
@font-face{{font-family:Assistant;font-weight:700;src:url(data:font/woff2;base64,{B.ASSISTANT_LA_700}) format("woff2");unicode-range:U+0000-00FF,U+2000-206F,U+25A0-25FF}}
@font-face{{font-family:Antonio;font-weight:700;src:url(data:font/woff2;base64,{B.ANTONIO_700}) format("woff2")}}
:root{{--paper:#f5f7fa;--ink:#16203a;--muted:#5b6478;--line:#dfe4ec;--navy:{NAVY};--red:{RED};--blue:{BLUE}}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}html,body{{overflow-x:hidden}}body{{margin:0;background:var(--paper);color:var(--ink);font:17px/1.65 Assistant,"Segoe UI",Arial,sans-serif}}
:focus-visible{{outline:3px solid var(--blue);outline-offset:2px}}.ltr{{direction:ltr;unicode-bidi:isolate}}bdi{{unicode-bidi:isolate}}
.mast{{background:var(--navy);color:#fff;border-bottom:4px solid var(--red)}}.mast>div{{max-width:1180px;margin:0 auto;padding:18px 24px;display:flex;align-items:center;gap:20px;flex-wrap:wrap}}
.mast img{{height:30px;display:block;background:#fff;padding:8px 14px;border-radius:6px;box-sizing:content-box}}.mast .tag{{margin-inline-start:auto;font-size:14px;opacity:.85}}
.wrap{{max-width:1180px;margin:0 auto;padding:0 24px 80px;display:grid;grid-template-columns:minmax(0,1fr) 260px;gap:48px}}.wrap>*{{min-width:0}}
.hero{{grid-column:1/-1;padding:34px 0 8px}}.hero h1{{margin:0 0 14px;font-size:38px;line-height:1.15;color:var(--navy)}}.hero .tk{{font:700 26px Antonio,sans-serif;letter-spacing:.04em;color:var(--muted);margin-inline-start:12px}}
.kpis{{display:grid;grid-template-columns:repeat(6,1fr);border-block:1px solid var(--line);margin:0 0 22px}}.kpi{{padding:12px 14px;border-inline-start:1px solid var(--line)}}.kpi:first-child{{border-inline-start:0;padding-inline-start:0}}
.kpi b{{display:block;font:700 26px Antonio,sans-serif;color:var(--navy)}}.kpi span{{font-size:14px;color:var(--muted)}}
.thesis{{margin:0 0 26px;padding:0;list-style:none;max-width:68ch;font-size:19px}}.thesis li{{padding-inline-start:16px;border-inline-start:3px solid var(--red);margin-bottom:8px}}
main section{{padding:34px 0 6px;border-top:3px solid var(--navy);margin-top:34px}}main section:first-of-type{{margin-top:0}}h2{{margin:0 0 12px;font-size:24px;color:var(--navy)}}h3{{font-size:17px;margin:20px 0 6px}}
p{{max-width:72ch;margin:0 0 14px}}small{{color:var(--muted)}}table{{width:100%;border-collapse:collapse;font-size:16px;margin:8px 0 18px}}th,td{{padding:9px 10px;border-bottom:1px solid var(--line);text-align:start;vertical-align:top}}
th{{font-weight:700;color:var(--muted);font-size:14px;border-bottom:2px solid var(--navy)}}td.ltr{{text-align:end;font-variant-numeric:tabular-nums}}td.na{{color:var(--muted);font-size:14px}}td[data-tip]{{cursor:help}}.tbl-scroll{{overflow-x:auto}}
.chart{{margin:6px 0 22px}}.chart figcaption b{{display:block;font-size:18px}}.chart figcaption span,.cap{{font-size:14px;color:var(--muted)}}.chart svg{{width:100%;height:auto;display:block}}
.grid{{stroke:#e6eaf0}}.axis{{stroke:#9aa3b5}}.ax{{font-size:11px;fill:#5b6478}}.lbl{{font-size:12px;font-weight:700;fill:#1d2433}}
.pair{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:20px}}.mini{{font-size:13px;width:auto}}details{{font-size:14px;color:var(--muted)}}summary{{cursor:pointer;padding:4px 0}}
.dist{{display:flex;gap:2px;height:30px;margin-top:6px;direction:ltr}}.dist i{{display:flex;align-items:center;justify-content:center;color:#fff;font:700 13px Assistant;font-style:normal;border-radius:4px;min-width:6px}}
.r52{{display:flex;align-items:center;gap:10px;direction:ltr;font-size:14px;margin-bottom:18px}}.r52 .bar{{flex:1;height:8px;border-radius:4px;background:#d6dce8;position:relative}}.r52 b{{position:absolute;top:-5px;width:4px;height:18px;border-radius:2px;background:var(--blue)}}
.sbs{{display:grid;grid-template-columns:1fr 1fr;gap:28px}}.sbs>div{{padding-inline-start:14px;border-inline-start:4px solid var(--blue)}}.sbs>div+div{{border-color:{ORANGE}}}ul{{padding-inline-start:20px}}
.badge{{display:inline-block;font-size:12px;font-weight:700;background:#e5edff;color:#1b3fa0;border-radius:4px;padding:1px 6px;margin-inline-start:6px}}ol.src{{padding-inline-start:26px;font-size:15px}}ol.src li{{margin-bottom:8px}}a{{color:var(--blue)}}sup a{{text-decoration:none;font-weight:700}}
.disc{{font-size:14px;color:var(--muted);border-top:1px solid var(--line);padding-top:16px;margin-top:30px}}aside{{position:sticky;top:16px;align-self:start;font-size:15px;padding-top:6px}}aside h3{{margin:0 0 8px}}aside dl{{margin:0 0 22px}}aside dt{{color:var(--muted);font-size:13px;margin-top:10px}}aside dd{{margin:0;font-weight:700}}
aside nav a{{display:block;padding:5px 10px;color:var(--ink);text-decoration:none;border-inline-start:3px solid transparent}}aside nav a:hover{{border-color:var(--red)}}
#tip{{position:fixed;pointer-events:none;background:#16203a;color:#fff;font-size:13px;padding:6px 9px;border-radius:6px;display:none;z-index:9;max-width:360px;direction:rtl}}
@media(max-width:900px){{.wrap{{grid-template-columns:1fr;gap:0}}aside dl,aside nav,aside h3{{display:none}}.kpis{{grid-template-columns:repeat(2,1fr)}}.kpi:nth-child(odd){{border-inline-start:0;padding-inline-start:0}}.kpi{{border-bottom:1px solid var(--line)}}.pair,.sbs{{grid-template-columns:1fr}}.hero h1{{font-size:30px}}}}
@media print{{aside nav{{display:none}}body{{background:#fff}}}}'''
JS = '''const tip=document.getElementById('tip');function show(t,x,y){tip.textContent=t;tip.style.display='block';tip.style.left=Math.max(8,Math.min(x+12,innerWidth-tip.offsetWidth-8))+'px';tip.style.top=(y+14)+'px'}
function hide(){tip.style.display='none'}document.querySelectorAll('[data-tip]').forEach(e=>{e.addEventListener('pointermove',v=>show(e.dataset.tip,v.clientX,v.clientY));e.addEventListener('pointerleave',hide);e.addEventListener('focus',()=>{const r=e.getBoundingClientRect();show(e.dataset.tip,r.left,r.top)});e.addEventListener('blur',hide)});'''


def main(argv):
    if len(argv) != 2:
        print(__doc__); return 2
    try:
        r = json.load(open(argv[0], encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as ex:
        print(f'cannot read {argv[0]}: {ex}'); return 2
    problems = V.validate(r, date.today())
    if problems:
        print('\n'.join(problems)); print('review.json does not validate; the page was not drawn.'); return 1
    open(argv[1], 'w', encoding='utf-8').write(Page(r).build())
    print(f'wrote {argv[1]} ({os.path.getsize(argv[1]) // 1024} KB)')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
