#!/usr/bin/env python3
# Writes prices.txt for the PoE2 Companion from poe.ninja's economy data (the Currency Exchange overviews).
# It is meant to run about once an hour on a server (a GitHub Action), never on a player's PC:
# poe.ninja asks desktop tools to read prices through their own backend, with a descriptive User-Agent.
#
#   python3 update_prices.py prices.txt                      fetch from poe.ninja and write the file
#   python3 update_prices.py prices.txt --from-json x.json   build from a saved overview instead (for tests)
import json, sys, os, time, urllib.request, urllib.parse

BASE = 'https://poe.ninja'
AGENT = 'PoE2Companion-relay/1.0 (+https://github.com/%s)' % os.environ.get('GITHUB_REPOSITORY', 'unknown/unknown')

from currency_notes import DOES, EXTRA, GROUPS

def get(path):
    req = urllib.request.Request(BASE + path, headers={'User-Agent': AGENT, 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode('utf-8'))

def clean(s):
    return ' '.join(str(s).replace('|', '/').split()).encode('ascii', 'ignore').decode('ascii')

def aliases(name, cid):
    n = name.lower()
    a = [n]
    if n.startswith('orb of '): a.append(n[7:])
    if n.endswith(' orb'): a.append(n[:-4])
    if cid and cid.lower() not in a: a.append(cid.lower())
    for x in EXTRA.get(name, '').split(','):
        if x and x not in a: a.append(x)
    return ','.join(a)

def build(overview, league, read, others=None):
    names = {}
    for it in overview.get('items') or []: names[it['id']] = it['name']
    for it in (overview.get('core') or {}).get('items') or []: names[it['id']] = it['name']
    out = ['# Currency prices for the PoE2 Companion, in Divine Orbs. From poe.ninja economy data (the Currency Exchange overview).',
           '# P lines: name | how a price may be written | worth in divine | traded volume in divine | what it does | the currency it trades against most',
           '# I lines, other things the exchange trades: name | worth in divine | traded volume in divine | group | the currency it trades against most',
           'league=' + clean(league), 'read=' + read, 'unit=' + clean((overview.get('core') or {}).get('primary', 'divine')), 'source=poe.ninja']
    n = 0
    for l in overview['lines']:
        name = clean(names.get(l['id'], l['id']))
        try: v = float(l['primaryValue'])
        except Exception: continue
        if not (v > 0): continue
        partner = clean(names.get(l.get('maxVolumeCurrency'), l.get('maxVolumeCurrency') or ''))
        out.append('P|%s|%s|%s|%d|%s|%s' % (name, aliases(name, clean(l['id'])), repr(float('%.5g' % v)), int(round(float(l.get('volumePrimaryValue') or 0))), DOES.get(name, ''), partner))
        n += 1
    if n < 10: raise SystemExit('only %d prices came back: not writing the file' % n)
    seen = set(x.split('|')[1].lower() for x in out if x.startswith('P|'))
    for group, ov in (others or []):
        gn = dict(names)
        for it in ov.get('items') or []: gn[it['id']] = it['name']
        for it in (ov.get('core') or {}).get('items') or []: gn[it['id']] = it['name']
        for l in ov.get('lines') or []:
            name = clean(gn.get(l['id'], l['id']))
            try: v = float(l['primaryValue'])
            except Exception: continue
            if not (v > 0) or name.lower() in seen: continue
            seen.add(name.lower())
            partner = clean(gn.get(l.get('maxVolumeCurrency'), l.get('maxVolumeCurrency') or ''))
            out.append('I|%s|%s|%d|%s|%s' % (name, repr(float('%.5g' % v)), int(round(float(l.get('volumePrimaryValue') or 0))), clean(group), partner))
            n += 1
    return '\r\n'.join(out) + '\r\n', n

if __name__ == '__main__':
    dst = sys.argv[1]
    if len(sys.argv) > 3 and sys.argv[2] == '--from-json':
        saved = json.load(open(sys.argv[3], encoding='utf-8'))
        text, n = build(saved['overview'], saved['league'], saved['read'], saved.get('others'))
    else:
        leagues = get('/poe2/api/economy/leagues')
        league = os.environ.get('POE2_LEAGUE') or leagues[0]['id']
        ov = get('/poe2/api/economy/exchange/current/overview?league=%s&type=Currency' % urllib.parse.quote(league))
        # the time is written in US Central time, the time zone the Companion's owner plays in
        os.environ['TZ'] = os.environ.get('PRICES_TZ', 'America/Chicago'); time.tzset()
        others = []
        for kind, shown in GROUPS:
            # one group failing must not cost the currency prices
            try:
                time.sleep(1)
                others.append((shown, get('/poe2/api/economy/exchange/current/overview?league=%s&type=%s' % (urllib.parse.quote(league), kind))))
            except Exception as e:
                print('skipped', kind, '-', e)
        text, n = build(ov, league, time.strftime('%Y-%m-%d %H:%M'), others)
    open(dst, 'w', encoding='ascii', newline='').write(text)
    print(n, 'prices written to', dst)
