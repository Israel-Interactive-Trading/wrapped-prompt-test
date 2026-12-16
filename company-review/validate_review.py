#!/usr/bin/env python3
"""Validate a company-review research file (review.json) before any page is built.

Usage:  python validate_review.py review.json [--today YYYY-MM-DD]
Exit 0: valid. Exit 1: problems (printed one per line, "FAIL <check>: <detail>"). Exit 2: unreadable file.
Standard library only.

review.json
  company   name, ticker, exchange, as_of (YYYY-MM-DD),
            fiscal_years ["FY2023","FY2024","FY2025"], quarters ["Q4 2025","Q1 2026","Q2 2026","Q3 2026"]
  sources   [{id, title, publisher, url (https), date, kind: annual|quarterly|release|price|analyst|other, primary: bool}]
  figures   [{key, period, value, reported, scale, source, quote}]
              value    number in the file's unit (money in USD millions, EPS in USD, shares in millions)
              reported the number exactly as the source prints it (for example "115.8" or "(0.21)")
              scale    factor that turns the reported number into value (1000 for "billion" -> millions)
                       capex is stored as a positive number even when the filing prints it in parentheses
                       debt may be a phrase such as "no outstanding indebtedness" with value 0, if the quote contains it
              quote    one sentence copied from the source; it must contain `reported`
  missing   [{key, period, tried: [source ids or URLs]}]   at least two tried before a gap is allowed
  derived   [{key, period, formula, inputs: {name: figure key at the same period}, value}]
  price     {value, date, source}                          the quote used for valuation
  analysts  {source, target_low, target_median, target_high, buy, hold, sell, count} or null   numbers only; source dated within 30 days of as_of
  market    {market_cap_musd, low_52w, high_52w}             numbers only
  price_history  optional {dates[YYYY-MM-DD], close[], benchmark[], benchmark_name, source}   at least 30 points
  events    [{date, fact, source, interpretation}]         fact and interpretation kept apart
  narrative {thesis[3], bull[2-6], bear[2-6], watch[1-6]} each item {text, refs}; refs point into this file:
              figure:revenue/FY2025   derived:fcf_yield_pct/TTM to Q3 2026   event:2026-11-05   price   analysts   market
              no buy/sell/hold wording; analyst ratings appear only in the analysts block
"""
import json, re, sys
from datetime import date, datetime, timedelta

CORE_KEYS = ['revenue', 'operating_income', 'net_income', 'eps_diluted', 'diluted_shares',
             'operating_cash_flow', 'capex', 'cash', 'debt']
KINDS = {'annual', 'quarterly', 'release', 'price', 'analyst', 'other'}
FORMULAS = {  # name -> function of the named inputs
    'free_cash_flow': lambda i: i['operating_cash_flow'] - i['capex'],
    'pe_trailing': lambda i: i['price'] / i['eps_ttm'],
    'fcf_yield_pct': lambda i: 100 * i['free_cash_flow_ttm'] / i['market_cap'],
}
ADVICE_PHRASES = ['כדאי לקנות', 'מומלץ לקנות', 'כדאי למכור', 'מומלץ למכור', 'כדאי להשקיע', 'ממליץ', 'המלצה לקנות',
                  'you should buy', 'you should sell', 'we recommend', 'i recommend', 'worth buying', 'a buy', 'strong buy', 'price target of our own']
MIN_PRIMARY_SOURCES, MIN_PRIMARY_SHARE, MAX_PRICE_AGE_DAYS, MAX_ANALYST_AGE_DAYS = 3, 0.5, 5, 30
REL_TOL = 0.005
EPS_CONSISTENCY_TOL = 0.25  # net income vs EPS x diluted shares; catches column or unit mix-ups


def parse_date(s):
    try:
        return datetime.strptime(s, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def parse_reported(s):
    """'115.8' -> 115.8, '(0.21)' -> -0.21, '1,234.5' -> 1234.5, '-3' -> -3.0. None if not a number."""
    if not isinstance(s, str):
        return None
    t = s.strip().replace(',', '').replace('$', '')
    neg = t.startswith('(') and t.endswith(')')
    t = t.strip('()')
    try:
        v = float(t)
    except ValueError:
        return None
    return -abs(v) if neg else v


def norm(s):
    """Collapse whitespace and the space SEC tables put before a closing bracket: "(91,853 )" -> "(91,853)"."""
    return re.sub(r'\s+\)', ')', re.sub(r'\s+', ' ', s or '')).strip()


def validate(r, today=None):
    problems = []
    fail = lambda check, detail: problems.append(f'FAIL {check}: {detail}')
    today = today or date.today()
    co, srcs = r.get('company') or {}, r.get('sources') or []
    figs, miss = r.get('figures') or [], r.get('missing') or []

    # --- company ---
    as_of = parse_date(co.get('as_of'))
    for k in ('name', 'ticker', 'exchange'):
        if not co.get(k):
            fail('company', f'missing {k}')
    if not as_of:
        fail('company', 'as_of must be YYYY-MM-DD')
    elif as_of > today:
        fail('company', f'as_of {as_of} is in the future')
    elif (today - as_of).days > 7:
        fail('company', f'as_of {as_of} is more than 7 days old; refresh the research')
    years, quarters = co.get('fiscal_years') or [], co.get('quarters') or []
    if len(years) != 3 or len(quarters) != 4:
        fail('periods', 'need exactly 3 fiscal_years and 4 quarters')

    # --- sources ---
    ids = {}
    for s in srcs:
        sid = s.get('id')
        if not sid or sid in ids:
            fail('sources', f'missing or duplicate id {sid!r}')
        ids[sid] = s
        if not str(s.get('url', '')).startswith('https://'):
            fail('sources', f'{sid}: url must be https')
        if not parse_date(s.get('date')):
            fail('sources', f'{sid}: date must be YYYY-MM-DD')
        if s.get('kind') not in KINDS:
            fail('sources', f'{sid}: kind must be one of {sorted(KINDS)}')
        if not s.get('publisher'):
            fail('sources', f'{sid}: missing publisher')
    primary = [s for s in srcs if s.get('primary')]
    if len(primary) < MIN_PRIMARY_SOURCES:
        fail('primary-sources', f'{len(primary)} primary sources, need at least {MIN_PRIMARY_SOURCES}')
    for kind in ('annual', 'quarterly'):
        if not any(s.get('kind') == kind and s.get('primary') for s in srcs):
            fail('primary-sources', f'no primary source of kind {kind}')

    # --- figures ---
    index = {}
    for f in figs:
        tag = f"{f.get('key')}/{f.get('period')}"
        if (f.get('key'), f.get('period')) in index:
            fail('figures', f'{tag}: duplicate')
        index[(f.get('key'), f.get('period'))] = f
        if f.get('source') not in ids:
            fail('figure-source', f'{tag}: source {f.get("source")!r} is not in sources')
            continue
        if not norm(f.get('quote')):
            fail('figure-quote', f'{tag}: no quote')
            continue
        if not isinstance(f.get('value'), (int, float)) or isinstance(f.get('value'), bool):
            fail('figure-value', f'{tag}: value must be a number')
            continue
        rep = f.get('reported')
        if not rep or norm(rep) not in norm(f['quote']):
            fail('figure-quote', f'{tag}: the quote does not contain the reported number {rep!r}')
        num = parse_reported(rep)
        if num is None and f.get('key') == 'debt' and f['value'] == 0 and rep and norm(rep) in norm(f['quote']):
            continue  # a filing that states there is no debt: reported is the phrase, value is 0
        if num is None:
            fail('figure-value', f'{tag}: reported {rep!r} is not a number')
        else:
            want = num * f.get('scale', 1)
            if f.get('key') == 'capex':
                want = abs(want)  # filings print capex as an outflow, "(840)"; the file stores it as a positive number
            if abs(f['value'] - want) > max(REL_TOL * abs(want), 1e-9):
                fail('figure-value', f'{tag}: value {f["value"]} does not match reported {rep} x scale {f.get("scale", 1)} = {want}')
    share = sum(1 for f in figs if ids.get(f.get('source'), {}).get('primary')) / len(figs) if figs else 0
    if share < MIN_PRIMARY_SHARE:
        fail('primary-sources', f'only {share:.0%} of figures come from primary sources, need {MIN_PRIMARY_SHARE:.0%}')

    # --- core rows: present, or a documented gap after two sources were tried ---
    gaps = {(m.get('key'), m.get('period')): m for m in miss}
    for period in list(years) + list(quarters):
        for key in CORE_KEYS:
            if (key, period) in index:
                continue
            g = gaps.get((key, period))
            if not g:
                fail('core-rows', f'{key}/{period}: neither a figure nor a "missing" entry')
            elif len(g.get('tried') or []) < 2:
                fail('core-rows', f'{key}/{period}: marked missing after fewer than 2 sources were tried')

    # --- consistency: net income vs EPS x diluted shares ---
    for period in list(years) + list(quarters):
        v = {k: index[(k, period)]['value'] for k in ('net_income', 'eps_diluted', 'diluted_shares') if (k, period) in index}
        if len(v) == 3 and v['net_income']:
            implied = v['eps_diluted'] * v['diluted_shares']
            if abs(implied - v['net_income']) > EPS_CONSISTENCY_TOL * abs(v['net_income']):
                fail('consistency', f'{period}: EPS x diluted shares = {implied:.1f} but net income = {v["net_income"]:.1f}')

    # --- derived figures are recomputed, not trusted ---
    for d in r.get('derived') or []:
        tag = f"{d.get('key')}/{d.get('period')}"
        fn = FORMULAS.get(d.get('formula'))
        if not fn:
            fail('derived', f'{tag}: unknown formula {d.get("formula")!r}')
            continue
        try:
            got = fn(d.get('inputs') or {})
        except (KeyError, TypeError, ZeroDivisionError) as e:
            fail('derived', f'{tag}: cannot compute ({type(e).__name__}: {e})')
            continue
        if not isinstance(d.get('value'), (int, float)) or abs(got - d['value']) > max(REL_TOL * abs(got), 1e-9):
            fail('derived', f'{tag}: stated {d.get("value")} but {d["formula"]} gives {got:.4g}')

    # --- price ---
    p = r.get('price') or {}
    pd = parse_date(p.get('date'))
    if not isinstance(p.get('value'), (int, float)) or not pd or p.get('source') not in ids:
        fail('price', 'price needs value, date and a known source')
    elif as_of and not (0 <= (as_of - pd).days <= MAX_PRICE_AGE_DAYS):
        fail('price', f'price dated {pd} is not within {MAX_PRICE_AGE_DAYS} days before as_of {as_of}')

    # --- analysts ---
    a = r.get('analysts')
    if a is not None:
        sd = parse_date((ids.get(a.get('source')) or {}).get('date'))
        if not sd:
            fail('analysts', 'analyst data needs a known, dated source')
        elif as_of and abs((as_of - sd).days) > MAX_ANALYST_AGE_DAYS:
            fail('analysts', f'analyst source dated {sd} is more than {MAX_ANALYST_AGE_DAYS} days from as_of')
    elif not any(m.get('key') == 'analysts' for m in miss):
        fail('analysts', 'neither analysts data nor a "missing" entry for key "analysts"')

    # --- events: fact and interpretation separate, each dated and sourced ---
    for e in r.get('events') or []:
        tag = f'event {e.get("date")}'
        if not parse_date(e.get('date')):
            fail('events', f'{tag}: bad date')
        if e.get('source') not in ids:
            fail('events', f'{tag}: unknown source')
        if not norm(e.get('fact')):
            fail('events', f'{tag}: no fact')
    # --- numeric blocks: values the page prints must be numbers, never text ---
    isnum = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    for blk, keys in (('market', ('market_cap_musd', 'low_52w', 'high_52w')),
                      ('analysts', ('target_low', 'target_median', 'target_high', 'buy', 'hold', 'sell', 'count'))):
        for k in keys:
            v = (r.get(blk) or {}).get(k)
            if v is not None and not isnum(v):
                fail('numeric-fields', f'{blk}.{k} must be a number, found {type(v).__name__}')
    for k in ('buy', 'hold', 'sell', 'count'):
        v = (r.get('analysts') or {}).get(k)
        if isnum(v) and (v != int(v) or v < 0):
            fail('numeric-fields', f'analysts.{k} must be a whole number of 0 or more')
    ph = r.get('price_history')
    if ph is not None:
        ds, cl, bm = ph.get('dates'), ph.get('close'), ph.get('benchmark') or []
        if not (isinstance(ds, list) and isinstance(cl, list) and len(ds) == len(cl) and len(ds) >= 30):
            fail('price-history', 'dates and close must be lists of equal length, at least 30 points')
        else:
            if not all(isinstance(d, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', d) for d in ds):
                fail('price-history', 'every date must be a YYYY-MM-DD string')
            if not all(isnum(c) for c in cl + bm) or (bm and len(bm) != len(cl)):
                fail('price-history', 'close and benchmark must be numbers, with the same length')

    # --- narrative: every sentence cites evidence in this file, and none gives advice ---
    n = r.get('narrative')
    if not isinstance(n, dict):
        fail('narrative', 'narrative block is missing')
    else:
        need = {'thesis': (3, 3), 'bull': (2, 6), 'bear': (2, 6), 'watch': (1, 6)}
        for part, (lo, hi) in need.items():
            items = n.get(part) or []
            if not lo <= len(items) <= hi:
                fail('narrative', f'{part}: needs {lo} to {hi} items, found {len(items)}')
            for i, it in enumerate(items):
                text, refs = norm(it.get('text')), it.get('refs') or []
                if not text:
                    fail('narrative', f'{part}[{i}]: empty text')
                if not refs:
                    fail('narrative', f'{part}[{i}]: no refs, every sentence must cite evidence')
                for ref in refs:
                    if not ref_exists(r, index, ref):
                        fail('narrative', f'{part}[{i}]: ref {ref!r} does not point to anything in this file')
                for phrase in ADVICE_PHRASES:
                    if phrase in text.lower():
                        fail('no-advice', f'{part}[{i}]: contains advice wording {phrase!r}; the page gives no buy/sell/hold view')
    return problems


def ref_exists(r, index, ref):
    """refs: figure:key/period, derived:key/period, event:YYYY-MM-DD, price, analysts, market."""
    kind, _, rest = (ref or '').partition(':')
    if kind == 'figure':
        k, _, p = rest.partition('/'); return (k, p) in index
    if kind == 'derived':
        k, _, p = rest.partition('/'); return any(d.get('key') == k and d.get('period') == p for d in r.get('derived') or [])
    if kind == 'event':
        return any(e.get('date') == rest for e in r.get('events') or [])
    return ref in ('price', 'analysts', 'market') and bool(r.get(ref))


def main(argv):
    if not argv or argv[0].startswith('-'):
        print(__doc__); return 2
    today = None
    if '--today' in argv:
        today = parse_date(argv[argv.index('--today') + 1])
        if not today:
            print('--today must be YYYY-MM-DD'); return 2
    try:
        data = json.load(open(argv[0], encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as e:
        print(f'cannot read {argv[0]}: {e}'); return 2
    problems = validate(data, today)
    print('\n'.join(problems) if problems else 'OK: review.json passed every check')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
