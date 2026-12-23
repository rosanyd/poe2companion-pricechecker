#!/usr/bin/env python3
# Writes rates.json for the Currency Desk page (index.html) and, from the same download, prices.txt for the PoE2 Companion.
# One run reads poe.ninja's Currency Exchange overviews for the softcore league and its hardcore twin, once each.
# It runs on a server (the GitHub Action in .github/workflows/prices.yml), never on a player's PC.
#
#   python3 update_rates.py rates.json prices.txt            fetch from poe.ninja and write both files
#                                                            (does nothing while rates.json is under 25 minutes old, unless FORCE=1)
#   python3 update_rates.py rates.json --from-saved x.json    build rates.json from a saved read instead (for tests)
#
# rates.json: {"made": UTC time, "source": "poe.ninja", "leagues": [league, league]}
#   league: {"id", "name" (Softcore or Hardcore), "read" (UTC time), "ex" and "chaos" (how many make one Divine Orb), "items",
#            "px" (how the three big pairs really traded, each from its own market: ed = Exalted per Divine,
#            cd = Chaos per Divine, ec = Exalted per Chaos) and "pv" (how much each of those pairs traded, in divine)}
#   item:   [name, group, worth in divine, traded volume in divine, the currency it trades against most, that ratio,
#            change over 7 days in percent, the 7 daily points of that change]
import json, sys, os, time, calendar, urllib.parse

import update_prices as up
from currency_notes import GROUPS

FRESH = 25 * 60  # seconds: do not ask poe.ninja again while the saved prices are newer than this


def sig(x, n=5):
    return float('%.*g' % (n, float(x)))


def pack(league_id, shown, overviews, read, px=None, pv=None):
    names = {}
    for _, ov in overviews:
        for it in (ov.get('items') or []) + ((ov.get('core') or {}).get('items') or []):
            names[it['id']] = it['name']
    core = overviews[0][1].get('core') or {}
    rates = core.get('rates') or {}
    items, seen = [], set()
    for group, ov in overviews:
        for l in ov.get('lines') or []:
            name = names.get(l['id'], l['id'])
            try:
                v = float(l['primaryValue'])
            except Exception:
                continue
            if not (v > 0) or name.lower() in seen:
                continue
            seen.add(name.lower())
            sp = l.get('sparkline') or {}
            pts = [int(round(float(p))) for p in (sp.get('data') or []) if p is not None]
            chg = sp.get('totalChange')
            items.append([name, group, sig(v), round(float(l.get('volumePrimaryValue') or 0), 1),
                          names.get(l.get('maxVolumeCurrency'), l.get('maxVolumeCurrency') or ''),
                          sig(l.get('maxVolumeRate') or 0), None if chg is None else round(float(chg), 1), pts])
    if len(items) < 10 or not rates.get('exalted') or not rates.get('chaos'):
        raise ValueError('only %d prices came back for %s' % (len(items), league_id))
    out = {'id': league_id, 'name': shown, 'read': read, 'ex': sig(rates['exalted']), 'chaos': sig(rates['chaos']), 'items': items}
    if px:
        out['px'], out['pv'] = px, pv or {}
    return out


def pairs(league, ov):
    # Exalted for Chaos has its own market. Its price is read here, not worked out from the two Divine prices,
    # so the page can tell whether going through the third currency beats a straight swap.
    ids = dict((it['id'], it.get('detailsId')) for it in (ov.get('core') or {}).get('items') or [])

    def det(cid):
        time.sleep(1)
        d = up.get('/poe2/api/economy/exchange/current/details?league=%s&type=Currency&id=%s' % (urllib.parse.quote(league), urllib.parse.quote(ids[cid])))
        return dict((p['id'], p) for p in d.get('pairs') or [])
    dv, ch = det('divine'), det('chaos')
    px, pv = {}, {}
    for key, p in (('ed', dv.get('exalted')), ('cd', dv.get('chaos')), ('ec', ch.get('exalted'))):
        if p and float(p.get('rate') or 0) > 0:
            px[key] = sig(p['rate'])
            pv[key] = round(float(p.get('volumePrimaryValue') or 0), 1)
    return px, pv


def fetch(league):
    q = urllib.parse.quote(league)
    ov = up.get('/poe2/api/economy/exchange/current/overview?league=%s&type=Currency' % q)
    others = []
    for kind, shown in GROUPS:
        try:  # one group failing must not cost the currency prices
            time.sleep(1)
            others.append((shown, up.get('/poe2/api/economy/exchange/current/overview?league=%s&type=%s' % (q, kind))))
        except Exception as e:
            print('skipped', league, kind, '-', e)
    try:
        px, pv = pairs(league, ov)
    except Exception as e:  # the page then works the third pair out from the other two, as before
        print('no pair prices for', league, '-', e)
        px, pv = {}, {}
    return ov, others, px, pv


def utc_now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


if __name__ == '__main__':
    dst = sys.argv[1]
    if len(sys.argv) > 3 and sys.argv[2] == '--from-saved':
        saved = json.load(open(sys.argv[3], encoding='utf-8'))
        tabs = saved['out']
        ovs = [('Currency', tabs['Currency'])] + [(shown, tabs[kind]) for kind, shown in GROUPS if kind in tabs]
        read = saved.get('when') or utc_now()
        leagues = [pack('Conquerors of Wraeclast', 'Softcore', ovs, read), pack(saved['league']['id'], 'Hardcore', ovs, read)]
    else:
        old = {}
        try:  # a league that fails this time keeps its last good prices, with their old time
            last = json.load(open(dst, encoding='utf-8'))
            old = dict((l['id'], l) for l in last['leagues'])
            age = time.time() - calendar.timegm(time.strptime(last['made'], '%Y-%m-%dT%H:%M:%SZ'))
        except Exception:
            age = None
        if age is not None and 0 <= age < FRESH and not os.environ.get('FORCE'):
            # the schedule offers a start every 10 minutes because GitHub skips many of them; poe.ninja is only read when the file is old
            print('prices are %d minutes old: nothing to do' % (age // 60))
            raise SystemExit(0)
        ids = [l['id'] for l in up.get('/poe2/api/economy/leagues')]
        soft = os.environ.get('POE2_LEAGUE') or ids[0]
        hard = next((i for i in ids if i != soft and i.lower().startswith('hc') and soft.lower() in i.lower()), 'HC ' + soft)
        leagues = []
        for lid, shown in ((soft, 'Softcore'), (hard, 'Hardcore')):
            try:
                ov, others, px, pv = fetch(lid)
                leagues.append(pack(lid, shown, [('Currency', ov)] + others, utc_now(), px, pv))
                if shown == 'Softcore' and len(sys.argv) > 2:
                    # prices.txt for the Companion, exactly as update_prices.py writes it (its time is US Central)
                    os.environ['TZ'] = os.environ.get('PRICES_TZ', 'America/Chicago'); time.tzset()
                    text, n = up.build(ov, lid, time.strftime('%Y-%m-%d %H:%M'), others)
                    open(sys.argv[2], 'w', encoding='ascii', newline='').write(text)
                    print(n, 'prices written to', sys.argv[2])
            except Exception as e:
                print('league', lid, 'failed -', e)
                if lid in old:
                    leagues.append(old[lid])
        if not leagues:
            raise SystemExit('no league came back: not writing the file')
    json.dump({'made': utc_now(), 'source': 'poe.ninja', 'leagues': leagues}, open(dst, 'w', encoding='utf-8'), separators=(',', ':'))
    print('rates written to', dst, '-', ', '.join('%s %d items' % (l['name'], len(l['items'])) for l in leagues))
