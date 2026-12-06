#!/usr/bin/env python3
"""Tests for tools/field_report.py on a made-up export (run: python3 tests/field_report_test.py)."""
import json, math, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
import field_report as fr

ROUTE = [
    {'type': 'walk', 'dist': 20, 'bearing': 90, 'floor': 'L3', 'leg': 'L3:a>L3:b'},
    {'type': 'walk', 'dist': 10, 'bearing': 0, 'floor': 'L3', 'leg': 'L3:b>L3:c'},
    {'type': 'stop', 'dist': 0, 'bearing': None, 'floor': 'L3', 'leg': None},
]


def walk(n, early=False, wrong=False, off=12.0, as_object=False):
    """One walk: 28 steps on stretch 0 then Next, 14 on stretch 1 then auto (optionally Back = too early)."""
    ev, t = [{'t': 0, 'k': 'start', 'i': 0}], 0
    for _ in range(28):
        t += 550; ev.append({'t': t, 'k': 'step', 'i': 0})
    if wrong:
        ev.append({'t': t + 10, 'k': 'wrong', 'i': 0})
    t += 300; ev.append({'t': t, 'k': 'manual', 'i': 0, 'to': 1})
    for _ in range(14):
        t += 550; ev.append({'t': t, 'k': 'step', 'i': 1})
    t += 10; ev.append({'t': t, 'k': 'auto', 'i': 1, 'to': 2})
    if early:
        t += 2000; ev.append({'t': t, 'k': 'manual', 'i': 2, 'to': 1})
    t += 500; ev.append({'t': t, 'k': 'end', 'i': 2, 'why': 'arrived'})
    legs = [{'leg': 'L3:a>L3:b', 'steps': 28, 'stepM': 0.72, 'dist': 20, 'how': 'next', 'off': off, 'steady': 0.9},
            {'leg': 'L3:b>L3:c', 'steps': 14, 'stepM': 0.72, 'dist': 10, 'how': 'auto', 'off': off + 1, 'steady': 0.85}]
    # A steady 1.8 Hz walking signal at 50 Hz, so the step recount has something to count.
    accel = [round(9.8 + 2.5 * math.sin(2 * math.pi * 1.8 * j / 50), 2) for j in range(50 * 20)]
    chunk0 = {'t': t // 2, 'events': ev[:20], 'headings': [[100, 101, 0.9]], 'accel': accel, 'a0': 0, 'dt': 20}
    chunk1 = {'t': t, 'events': ev[20:], 'legs': legs, 'end': 'arrived'}
    if as_object:  # Firebase sends sparse arrays as objects
        chunk1['events'] = {str(k): v for k, v in enumerate(chunk1['events'])}
    return {'meta': {'at': 1796600000000 + n, 'dev': f'phone{n % 3:03d}', 'device': 'iOS' if n % 2 else 'Android', 'browser': 'Safari' if n % 2 else 'Chrome',
                     'stepM': 0.72, 'north': 0, 'motion': True, 'compass': True, 'route': ROUTE},
            'chunks': {'0000': chunk0, '0001': chunk1}}


def main():
    data = {f'wtest{n:06d}': walk(n, early=n < 4, wrong=n % 2 == 0, as_object=n == 5) for n in range(12)}
    data['wbroken0001'] = {'chunks': {'0000': {'t': 1}}}           # no meta: ignored
    walks = fr.load_walks({'test': data})
    assert len(walks) == 12, len(walks)
    o = fr.analyse(walks, (0.8, 0.4, 300))
    assert o['phones'] == 3, o['phones']
    assert o['ended']['arrived'] == 12
    legs = {l['leg']: l for l in o['legs']}
    a, b = legs['L3:a>L3:b'], legs['L3:b>L3:c']
    assert a['walked'] == 12 and a['wrong'] == 6, a
    assert b['early'] == 4, b
    assert a['scale'] == round(28 * 0.72 / 20, 2), a          # 1.01: map distance is right
    assert abs(o['north']['mean'] - 12.5) < 0.6 and o['north']['n'] == 24, o['north']
    assert 'L3' in o['northByFloor']
    assert 1.7 < o['steps']['cadence'] < 1.9, o['steps']
    assert o['steps']['stridePerPhone'], o['steps']
    rc = o['steps']['recount']
    assert rc['recounted'] > 0 and rc['logged'] > 0, rc
    text = fr.report(o)
    assert 'Stretches that go wrong' in text and 'L3:a>L3:b' in text
    # empty export still reports
    assert 'No walks yet' in fr.report(fr.analyse([]))
    # command line, JSON and file output
    with tempfile.TemporaryDirectory() as d:
        src, out = os.path.join(d, 'w.json'), os.path.join(d, 'r.md')
        with open(src, 'w') as f:
            json.dump(data, f)
        fr.main([src, '-o', out])
        assert open(out).read().startswith('# ShelfFinder field test report')
    print('field_report: all tests passed')


if __name__ == '__main__':
    main()
