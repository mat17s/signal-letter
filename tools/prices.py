"""Fetch the 10 market prices for the site and widget and write data/markets.json.

usage: python3 -I tools/prices.py [--dry-run]

Runs on GitHub Actions every hour (see .github/workflows/prices.yml). No API key.
Source: Yahoo Finance chart API (unofficial, free). Bitcoin falls back to CoinGecko.
A price that cannot be fetched keeps its last value and gets "stale": true; nothing is ever guessed.
Only public market quotes live here: no holdings, accounts or portfolio data.
"""
import json, sys, time, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data/markets.json'
ZRH = ZoneInfo('Europe/Zurich')
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'

# key, name, Yahoo symbol, ccy, price decimals, kind
MARKETS = [
    ('SPX', 'S&P 500', '^GSPC', 'pts', 2, 'pct'),
    ('NDQ', 'Nasdaq', '^IXIC', 'pts', 2, 'pct'),
    ('DJI', 'Dow Jones', '^DJI', 'pts', 2, 'pct'),
    ('SMI', 'SMI', '^SSMI', 'pts', 2, 'pct'),
    ('BTC', 'Bitcoin', 'BTC-USD', 'USD', 0, 'crypto'),
    ('XAU', 'Gold', 'GC=F', 'USD', 1, 'pct'),
    ('BRENT', 'Brent', 'BZ=F', 'USD', 2, 'pct'),
    ('US10Y', 'US 10-year', '^TNX', None, 3, 'bp'),
    ('EURCHF', 'EUR/CHF', 'EURCHF=X', '', 4, 'pct'),
    ('USDCHF', 'USD/CHF', 'CHF=X', '', 4, 'pct'),
]


def get_json(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            err = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f'{url}: {err}')


def yahoo(symbol, rng, interval):
    q = urllib.request.quote(symbol)
    last = None
    for host in ('query1', 'query2'):
        try:
            d = get_json(f'https://{host}.finance.yahoo.com/v8/finance/chart/{q}?range={rng}&interval={interval}', tries=2)
            res = d['chart']['result'][0]
            ts = res.get('timestamp') or []
            closes = res['indicators']['quote'][0].get('close') or []
            pts = [(t, c) for t, c in zip(ts, closes) if c is not None]
            return res['meta'], pts
        except Exception as e:  # try the other host
            last = e
    raise RuntimeError(f'{symbol}: {last}')


def change(kind, price, base):
    if base is None:
        return None
    if kind == 'bp':
        return round((price - base) * 100)
    return round((price / base - 1) * 100, 2)


def daily_quote(symbol, kind):
    meta, pts = yahoo(symbol, '1mo', '1d')
    price = meta['regularMarketPrice']
    t = meta['regularMarketTime']
    off = timedelta(seconds=meta.get('gmtoffset', 0))
    day = lambda ts: (datetime.fromtimestamp(ts, timezone.utc) + off).date()
    today = day(t)
    before = [(day(ts), c) for ts, c in pts if day(ts) < today]
    prev = before[-1][1] if before else None
    # w1: last Friday strictly before the quote's day (or the trading day before it, if that Friday was a holiday)
    fri = today - timedelta(days=(today.weekday() - 4) % 7 or 7)
    wk = [c for d, c in before if d <= fri]
    return price, t, change(kind, price, prev), change(kind, price, wk[-1] if wk else None)


def btc_quote():
    try:
        meta, pts = yahoo('BTC-USD', '8d', '1h')
        price, t = meta['regularMarketPrice'], meta['regularMarketTime']
        at = lambda secs: next((c for ts, c in reversed(pts) if ts <= t - secs), None)
        return price, t, change('pct', price, at(86400)), change('pct', price, at(7 * 86400))
    except Exception as e:
        print(f'BTC via Yahoo failed ({e}); trying CoinGecko', file=sys.stderr)
    d = get_json('https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=7')
    pts = d['prices']
    t, price = pts[-1][0] / 1000, pts[-1][1]
    at = lambda secs: next((p for ms, p in reversed(pts) if ms / 1000 <= t - secs), pts[0][1])
    return price, int(t), change('pct', price, at(86400)), change('pct', price, at(7 * 86400))


def main(dry):
    old = json.loads(OUT.read_text(encoding='utf8')) if OUT.exists() else {'items': []}
    old_items = {i['key']: i for i in old.get('items', [])}
    now = datetime.now(timezone.utc)
    items, fresh_times, failed = [], [], []
    for key, name, sym, ccy, dec, kind in MARKETS:
        try:
            price, t, d1, w1 = btc_quote() if kind == 'crypto' else daily_quote(sym, kind)
            it = {'key': key, 'name': name, 'price': round(price, dec)}
            if kind == 'bp':
                it.update(unit='%', d1bp=d1, w1bp=w1)
            else:
                it.update(ccy=ccy, d1=d1, w1=w1)
            it['at'] = datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            if ccy == 'pts':
                fresh_times.append(t)
        except Exception as e:
            failed.append(key)
            print(f'{key} ({sym}) failed: {e}', file=sys.stderr)
            if key not in old_items:
                continue
            it = dict(old_items[key], stale=True)
        items.append(it)
        time.sleep(0.5)

    if len(failed) == len(MARKETS):
        print('every price failed; data/markets.json left unchanged', file=sys.stderr)
        return 1
    # "intraday" = a stock index printed a price in the last 30 minutes
    intraday = any(now.timestamp() - t < 1800 for t in fresh_times)
    local = now.astimezone(ZRH)
    label = local.strftime('%a %-d %b, %H:%M') + (' · intraday' if intraday else ' · markets closed, last prices')
    if failed:
        label += f" · {len(failed)} kept from earlier ({', '.join(failed)})"
    data = {'asOf': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'intraday': intraday, 'items': items,
            'label': label, 'source': 'Yahoo Finance (automatic, hourly)'}
    text = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    print(text)
    if failed:
        print(f'::warning::prices kept from earlier: {", ".join(failed)}')
    if not dry:
        OUT.write_text(text, encoding='utf8')
    return 0


if __name__ == '__main__':
    sys.exit(main('--dry-run' in sys.argv))
