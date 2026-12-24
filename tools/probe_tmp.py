# temporary: check which free price sources answer from GitHub Actions (removed before merge)
import urllib.request
UA = 'signal-letter-prices/1.0 (+https://github.com/mat17s/signal-letter)'
URLS = [
    'https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=.SPX|.SSMI|@LCO.1|@GC.1|US10Y|EURCHF=|CHF=&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json',
    'https://stooq.com/q/l/?s=^spx&f=sd2t2ohlcv&h&e=csv',
    'https://api.frankfurter.app/latest?from=USD&to=CHF,CNY,EUR',
    'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all?type=daily_treasury_yield_curve&field_tdr_date_value=2026&page&_format=csv',
    'https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=5d&interval=1d',
]
for u in URLS:
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': UA}), timeout=20)
        print('OK', r.status, u[:70], r.read()[:500])
    except Exception as e:
        print('FAIL', u[:70], str(e)[:200])
