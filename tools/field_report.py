#!/usr/bin/env python3
"""Field-test report: turns the walk logs from ?test=1 phones into a list of what to fix.

Get the logs from Librarian -> Field test -> Download walk logs (or
`firebase database:get /walks/test > walks.json`), then:

    python3 tools/field_report.py walks.json            # report to the screen
    python3 tools/field_report.py walks.json -o report.md
    python3 tools/field_report.py walks.json --json     # numbers only, for scripts
    python3 tools/field_report.py walks.json --detector 0.8,0.4,300   # recount steps with other settings

It reads each walk (meta + chunks, see Field in src/template.html) and reports:
  * who walked: walks, phones, browsers, sensors, how walks ended
  * stretches (legs) that go wrong: false "Wrong way", "Compass unsure", moved on too early
    (Back within 10 s of an automatic move) or too late (Next tapped before it moved on)
  * distances: how far people really walked per stretch versus the map (steps x step length)
  * compass: the north offset across the building and per floor (same maths as C.summarizeWalks)
  * step counting: cadence, long gaps, and a recount from the raw motion samples
Standard library only, so it runs anywhere Python 3.8+ does.
"""
import argparse, json, math, statistics, sys
from collections import Counter, defaultdict

LEG_PREFIX = ('L1:', 'L2:', 'L3:', 'L4:', 'L5:')


def arr(x):
    """Firebase returns arrays as lists, or as {"0": .., "1": ..} objects when sparse."""
    if x is None:
        return []
    if isinstance(x, list):
        return [v for v in x if v is not None]
    if isinstance(x, dict):
        return [x[k] for k in sorted(x, key=lambda k: int(k) if str(k).isdigit() else 10**9) if x[k] is not None]
    return []


# ---- angles (ported from src/core.js so the numbers match the app) ----
def angle_diff(a, b):
    d = ((a - b) % 360 + 540) % 360 - 180
    return 180 if d == -180 else d


def circ_mean(degs):
    x = sum(math.cos(math.radians(d)) for d in degs)
    y = sum(math.sin(math.radians(d)) for d in degs)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def robust_angle(degs):
    if not degs:
        return None
    m0 = circ_mean(degs)
    d = [angle_diff(x, m0) for x in degs]
    d = [x for x in d if abs(x) <= 60]
    if not d:
        return None
    return {'mean': round(angle_diff(m0 + statistics.median(d), 0), 1), 'n': len(d)}


def step_detector(up=0.8, down=0.4, min_gap=300, fast_a=0.3, slow_a=0.02):
    """Same as C.makeStepDetector, fed with the magnitude the log stores."""
    st = {'fast': None, 'slow': None, 'armed': False, 'last': -math.inf}

    def feed(m, t):
        if st['fast'] is None:
            st['fast'] = st['slow'] = m
            return False
        st['fast'] += fast_a * (m - st['fast'])
        st['slow'] += slow_a * (m - st['slow'])
        if not st['armed'] and st['fast'] > st['slow'] + up:
            st['armed'] = True
        elif st['armed'] and st['fast'] < st['slow'] - down:
            st['armed'] = False
            if t - st['last'] >= min_gap:
                st['last'] = t
                return True
        return False
    return feed


# ---- reading the export ----
def load_walks(data):
    if isinstance(data, dict) and 'test' in data and isinstance(data['test'], dict):
        data = data['test']            # a /walks export
    walks = []
    for wid, w in (data or {}).items():
        if not isinstance(w, dict) or not isinstance(w.get('meta'), dict):
            continue
        chunks = w.get('chunks') or {}
        parts = [chunks[k] for k in sorted(chunks)] if isinstance(chunks, dict) else arr(chunks)
        ev, hd, legs, acc, end = [], [], [], [], None
        for c in parts:
            if not isinstance(c, dict):
                continue
            ev += [e for e in arr(c.get('events')) if isinstance(e, dict)]
            hd += [h for h in arr(c.get('headings')) if isinstance(h, list) and len(h) >= 3]
            legs += [r for r in arr(c.get('legs')) if isinstance(r, dict)]
            a = [v for v in arr(c.get('accel')) if isinstance(v, (int, float))]
            if a and isinstance(c.get('a0'), (int, float)):
                dt = c.get('dt') or 16.7
                if dt < 1:            # some browsers report seconds
                    dt *= 1000
                acc.append((c['a0'], dt, a))
            end = c.get('end') or end
        ev.sort(key=lambda e: e.get('t', 0))
        walks.append({'id': wid, 'meta': w['meta'], 'events': ev, 'headings': hd, 'legs': legs, 'accel': acc, 'end': end})
    walks.sort(key=lambda w: w['meta'].get('at') or 0)
    return walks


def leg_floor(leg):
    return leg.split(':')[0] if isinstance(leg, str) and leg.startswith(LEG_PREFIX) else '?'


def analyse(walks, detector=None):
    out = {'walks': len(walks)}
    out['devices'] = Counter(f"{w['meta'].get('device', '?')} / {w['meta'].get('browser', '?')}" for w in walks)
    out['phones'] = len({w['meta'].get('dev') for w in walks})
    out['ended'] = Counter(w['end'] or 'still open' for w in walks)
    out['noMotion'] = sum(1 for w in walks if not w['meta'].get('motion') and not any(e.get('k') == 'step' for e in w['events']))
    out['noCompass'] = sum(1 for w in walks if not w['meta'].get('compass') and not w['headings'])

    L = defaultdict(lambda: Counter())     # per stretch counters
    names = {}
    cadences, gaps, per_dev_stride = [], [], defaultdict(list)
    mins = 0.0
    for w in walks:
        route = arr(w['meta'].get('route'))
        last_auto = None
        prev_step_t = None
        steps_here = Counter()
        auto_left = set()      # steps the guide already moved on from by itself
        for e in w['events']:
            k, i, t = e.get('k'), e.get('i'), e.get('t', 0)
            if k == 'route':
                route = arr(e.get('route')) or route
                continue
            s = route[i] if isinstance(i, int) and 0 <= i < len(route) and isinstance(route[i], dict) else {}
            leg = s.get('leg') if s.get('type') == 'walk' else None
            if leg:
                names[leg] = s
            if k == 'step':
                steps_here[i] += 1
                if steps_here[i] == 1 and leg:
                    L[leg]['entered'] += 1
                if prev_step_t is not None and 0 < t - prev_step_t < 3000:
                    if t - prev_step_t < 1200:
                        cadences.append(1000 / (t - prev_step_t))
                    else:
                        gaps.append(t - prev_step_t)
                prev_step_t = t
            elif k in ('wrong', 'unsure', 'cue') and leg:
                L[leg][k] += 1
            elif k == 'auto':
                last_auto = (t, i)
                auto_left.add(i)
            elif k == 'manual':
                to = e.get('to')
                if isinstance(to, int) and isinstance(i, int):
                    if to < i and last_auto and t - last_auto[0] < 10000 and last_auto[1] == i - 1:
                        r = route[i - 1] if 0 <= i - 1 < len(route) else {}
                        if isinstance(r, dict) and r.get('leg'):
                            L[r['leg']]['early'] += 1
                    elif to > i and leg and steps_here[i] >= 3 and i not in auto_left:
                        L[leg]['late'] += 1
                last_auto = None
        if w['events']:
            mins += max(e.get('t', 0) for e in w['events']) / 60000
        for r in w['legs']:
            leg = r.get('leg')
            if not isinstance(leg, str):
                continue
            L[leg]['rows'] += 1
            if r.get('how') == 'next' and (r.get('steps') or 0) >= 4 and r.get('dist'):
                per_dev_stride[w['meta'].get('dev')].append(r['dist'] / r['steps'])
    out['minutes'] = round(mins, 1)

    # Distances and compass from the stretch rows (the same rows /walks/legs gets).
    rows = [dict(r, _floor=leg_floor(r.get('leg'))) for w in walks for r in w['legs'] if isinstance(r.get('leg'), str)]
    steady = [r for r in rows if isinstance(r.get('off'), (int, float)) and (r.get('steady') or 0) >= 0.7]
    out['north'] = robust_angle([r['off'] for r in steady])
    out['northByFloor'] = {f: robust_angle([r['off'] for r in steady if r['_floor'] == f]) for f in sorted({r['_floor'] for r in steady})}
    scale = defaultdict(list)
    for r in rows:
        if r.get('how') == 'next' and (r.get('steps') or 0) >= 3 and r.get('dist') and r.get('stepM'):
            scale[r['leg']].append(max(0.3, min(3, r['steps'] * r['stepM'] / r['dist'])))
    out['legs'] = []
    for leg, c in L.items():
        n = max(c['entered'], c['rows'], 1)
        item = {'leg': leg, 'floor': leg_floor(leg), 'walked': n, 'wrong': c['wrong'], 'unsure': c['unsure'], 'early': c['early'], 'late': c['late']}
        if len(scale[leg]) >= 3:
            item['scale'] = round(statistics.median(scale[leg]), 2)
            item['scaleN'] = len(scale[leg])
        item['trouble'] = round((c['wrong'] + c['unsure'] + c['early'] + c['late']) / n, 2)
        out['legs'].append(item)
    out['legs'].sort(key=lambda x: (-x['trouble'], -x['walked']))

    out['steps'] = {
        'cadence': round(statistics.median(cadences), 2) if cadences else None,
        'longGaps': len(gaps),
        'stepIntervals': len(cadences) + len(gaps),
        'stridePerPhone': {d: round(statistics.median(v), 2) for d, v in per_dev_stride.items() if len(v) >= 2},
    }
    if detector:
        logged = recount = 0
        for w in walks:
            feed = step_detector(*detector)
            for a0, dt, samples in w['accel']:
                for j, m in enumerate(samples):
                    recount += feed(m, a0 + j * dt)
            if w['accel']:
                logged += sum(1 for e in w['events'] if e.get('k') == 'step')
        out['steps']['recount'] = {'settings': detector, 'logged': logged, 'recounted': recount}
    return out


def report(o):
    p = []
    p.append('# ShelfFinder field test report\n')
    p.append(f"{o['walks']} walks from {o['phones']} phones, {o['minutes']} minutes of walking.\n")
    if not o['walks']:
        p.append('No walks yet. Check the field test is on (Librarian tab) and testers opened the ?test=1 link.')
        return '\n'.join(p)
    p.append('**Phones:** ' + ', '.join(f'{k} ({v})' for k, v in o['devices'].most_common()))
    p.append('**How walks ended:** ' + ', '.join(f'{k} ({v})' for k, v in o['ended'].most_common()))
    if o['noMotion'] or o['noCompass']:
        p.append(f"**Sensors:** {o['noMotion']} walks had no step counting and {o['noCompass']} had no compass.")
    p.append('\n## Stretches that go wrong\n')
    bad = [l for l in o['legs'] if l['trouble'] > 0]
    if not bad:
        p.append('No warnings or corrections so far.')
    else:
        p.append('| Stretch | Floor | Walked | False wrong way | Compass unsure | Moved on early | Moved on late |')
        p.append('|---|---|---:|---:|---:|---:|---:|')
        for l in bad[:25]:
            p.append(f"| {l['leg']} | {l['floor']} | {l['walked']} | {l['wrong']} | {l['unsure']} | {l['early']} | {l['late']} |")
    p.append('\n## Distances\n')
    sc = [l for l in o['legs'] if 'scale' in l]
    if not sc:
        p.append('Not enough stretches where people tapped Next at the turn (needs 3 per stretch).')
    for l in sorted(sc, key=lambda l: -abs(l['scale'] - 1)):
        flag = '' if abs(l['scale'] - 1) < 0.15 else ' (worth fixing)'
        p.append(f"- {l['leg']}: people walk about x{l['scale']} the map distance, from {l['scaleN']} walks{flag}")
    p.append('\n## Compass\n')
    n = o['north']
    p.append(f"North offset across the building: {n['mean']} degrees from {n['n']} steady stretches." if n else 'Not enough steady compass readings yet.')
    for f, v in o['northByFloor'].items():
        if v:
            p.append(f"- {f}: {v['mean']} degrees ({v['n']} stretches)")
    p.append('\n## Step counting\n')
    s = o['steps']
    if s['cadence']:
        p.append(f"Typical cadence {s['cadence']} steps a second. {s['longGaps']} of {s['stepIntervals']} step intervals were 1.2 to 3 s long (missed steps, or people pausing).")
    else:
        p.append('No step data yet.')
    for d, v in s['stridePerPhone'].items():
        p.append(f'- phone {d}: about {v} m per step on stretches finished with Next')
    if 'recount' in s:
        r = s['recount']
        p.append(f"\nRecount with up/down/minGap {r['settings']}: {r['recounted']} steps, against {r['logged']} the phones counted.")
    return '\n'.join(p) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('file', help='JSON downloaded from Librarian -> Download walk logs, or firebase database:get /walks/test')
    ap.add_argument('-o', '--out', help='write the report to this file')
    ap.add_argument('--json', action='store_true', help='print the numbers as JSON instead')
    ap.add_argument('--detector', help='recount steps with up,down,minGap (e.g. 0.8,0.4,300)')
    a = ap.parse_args(argv)
    with open(a.file, encoding='utf-8') as f:
        data = json.load(f)
    det = tuple(float(x) for x in a.detector.split(',')) if a.detector else None
    o = analyse(load_walks(data), det)
    text = json.dumps(o, indent=2, default=dict) if a.json else report(o)
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            f.write(text)
        print('Wrote', a.out)
    else:
        sys.stdout.write(text)
    return o


if __name__ == '__main__':
    main()
