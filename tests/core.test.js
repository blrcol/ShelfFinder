// Run: node tests/core.test.js
const assert = require('assert');
global.window = global;
require('../src/library-data.js');
const C = require('../src/core.js');
const D = window.SF_DATA;
const where = (c) => { const r = C.lookup(c, D); return r.ok ? r.block.id : r.reason; };
assert.strictEqual(where('B580 .A3'), 'A-BP');
assert.strictEqual(where('BR110 .J3'), 'BP-D');
assert.strictEqual(where('HX276 .M27'), 'HQ-HX');
assert.strictEqual(where('JC143 .M3'), 'J-KF');
assert.strictEqual(where('N5300 .G643'), 'N-NX');
assert.strictEqual(where('TR183 .S65'), 'TR-ZA');
assert.strictEqual(where('QH545.P4 C38'), 'cooley');
assert.strictEqual(where('REF PE1625 .O87'), 'REF');
assert.strictEqual(where('Y 4.AP 6/1:H 34'), 'GOVDOCS');
assert.strictEqual(C.route(C.buildGraph(D, 0.1), 'L5:ent', 'L1:gov', { avoidStairs: true }) !== null, true);
assert.ok(C.compareCall('B3279.H48 S413', 'B3313 .J43') < 0);
assert.ok(C.compareCall('BF441 .K238', 'B580 .A3') > 0);
assert.ok(C.compareCall('PS3511.I9 G7', 'PS3511.I9 G5') > 0);
const G = C.buildGraph(D, 0.1);
for (const k of Object.keys(G)) for (const e of D.entrances) assert.ok(C.route(G, e, k), `unreachable ${k} from ${e}`);
const r = C.route(G, 'L5:ent', 'L2:b_ABP', { avoidStairs: true });
assert.ok(r.path.every((p, i) => i === 0 || G[p].floor === G[r.path[i - 1]].floor || G[p].conn.kind === 'elevator'));
// Stairs (the default): no elevator rides anywhere in the building, and cost is the real effort.
const viaElev = (rt) => rt.path.some((p, i) => i > 0 && G[p].floor !== G[rt.path[i - 1]].floor && G[p].conn.kind === 'elevator');
for (const k of Object.keys(G)) { const rs = C.route(G, 'L5:ent', k, { avoidElevators: true }); assert.ok(rs && !viaElev(rs), `elevator used to reach ${k}`); assert.ok(rs.cost < 1000, `penalty leaked into cost for ${k}`); }
{ const a = C.route(G, 'L5:ent', 'L1:gov', {}), s = C.route(G, 'L5:ent', 'L1:gov', { avoidElevators: true }); assert.ok(s.cost >= a.cost); }
// Live catalog locations from the Level 3 floor plan get a real place, not a call-number guess
{ const at = (name, code) => { const p = C.catalogPlace({ libraryCode: 'case', libraryName: 'Case-Geyer Library', locationCode: code, locationName: name }, D); return p.node || p.status || p.kind; };
  assert.strictEqual(at('CASE Atlases', 'catl'), 'L3:atl'); assert.strictEqual(at('CASE Atlas Oversize', 'coatl'), 'L3:atl');
  assert.strictEqual(at('CASE Maps', 'cmap'), 'L3:maps'); assert.strictEqual(at('CASE Microfilm Journals', 'cmfmj'), 'L3:mform');
  assert.strictEqual(at('CASE Microfiche Docs', 'cmfcg'), 'L3:mform'); assert.strictEqual(at('CASE Indexes', 'cindex'), 'L3:ref');
  assert.strictEqual(at('CASE Newspapers', 'cnews'), 'L3:per'); assert.strictEqual(at('CASE Main', 'cmain'), 'call');
  for (const n of ['L3:atl', 'L3:maps', 'L3:mform']) assert.ok(C.route(G, 'L5:ent', n, { avoidElevators: true }), 'no route to ' + n); }
const mis = C.findMisshelved(D.books.filter((b) => b.loc && b.loc.face === 'W'));
assert.deepStrictEqual([...mis], [6]);
console.log('All tests passed');

// ---- Book cart trip planner: compare with brute force ----
{
  const G = C.buildGraph(D, 0.1);
  const all = ['L2:b_ABP', 'L4:b_PQPR', 'L2:b_HQHX', 'L3:ref', 'L1:gov', 'L4:b_NNX', 'L2:b_DSE'];
  const perms = (a) => a.length <= 1 ? [a] : a.flatMap((x, i) => perms(a.slice(0, i).concat(a.slice(i + 1))).map((p) => [x, ...p]));
  for (const end of [null, 'L3:circ']) {
    const t = C.planTrip(G, 'L5:ent', all, end, {});
    const cost = (o) => { const pts = ['L5:ent', ...o, ...(end ? [end] : [])]; let c = 0; for (let i = 0; i < pts.length - 1; i++) c += C.route(G, pts[i], pts[i + 1]).cost; return c; };
    const best = Math.min(...perms(all).map(cost));
    assert.ok(Math.abs(t.cost - best) < 1e-6, `trip not optimal ${t.cost} vs ${best}`);
    assert.strictEqual(t.legs.length, all.length + (end ? 1 : 0));
  }
  // large cart uses heuristic and still returns a valid tour
  const many = Object.keys(G).filter((k) => /b_/.test(k));
  const t2 = C.planTrip(G, 'L3:wEnt', many, 'L3:circ', {});
  assert.strictEqual(t2.order.length, many.length);
}
// ---- OCR label reading ----
{
  const W = (t, x, y) => ({ text: t, bbox: { x0: x - 10, y0: y - 5, x1: x + 10, y1: y + 5 } });
  const words = [W('BF', 300, 10), W('441', 302, 25), W('.K238', 299, 40), W('B', 100, 10), W('580', 101, 25), W('.A3', 99, 40), W('B128', 200, 10), W('.C8', 201, 25), W('E5', 200, 40), W('noise', 600, 200)];
  const r = C.extractCalls(words, D.books);
  assert.deepStrictEqual(r.map((x) => x.book.id), [1, 6, 4]);
  assert.deepStrictEqual([...C.outOfOrder(r)], [6]);
  const r2 = C.extractCallsFromLines('B580 .A3\nBF441 .K238\nB3313 .J43', D.books);
  assert.deepStrictEqual(r2.map((x) => x.book.id), [1, 4, 3]);
  assert.strictEqual(C.outOfOrder(r2).size, 1); // BF441 and B3313 swapped: one is flagged
}
// ---- CSV import ----
{
  const cat = C.catalogFromCSV('Title,Author,Call Number,ISBN,Availability\n"Sapiens, A Brief History",Harari,cb113 .h4613,978-0-06-231609-7,Available\nX,Y,B1 .A1,,Checked out\n');
  assert.strictEqual(cat.length, 2); assert.strictEqual(cat[0].title, 'Sapiens, A Brief History'); assert.strictEqual(cat[0].call, 'CB113 .H4613');
  assert.strictEqual(cat[0].isbn, '9780062316097'); assert.strictEqual(cat[1].status, 'out');
}
// ---- Firebase stream events ----
{
  let db = C.applyFbEvent({}, 'put', '/', { b1: { id: 1, status: 'shelf' } });
  db = C.applyFbEvent(db, 'put', '/b1/status', 'out'); assert.strictEqual(db.b1.status, 'out');
  db = C.applyFbEvent(db, 'patch', '/b1', { seen: 'x' }); assert.strictEqual(db.b1.seen, 'x'); assert.strictEqual(db.b1.status, 'out');
  db = C.applyFbEvent(db, 'put', '/b2', { id: 2 }); db = C.applyFbEvent(db, 'put', '/b1', null);
  assert.deepStrictEqual(Object.keys(db), ['b2']);
}
console.log('Extended tests passed');

// ---- Places & reading lists ----
{
  const G = C.buildGraph(D, 0.1);
  const rr = C.placesOf(G, 'restroom'); assert.ok(rr.length >= 5);
  assert.strictEqual(C.nearest(G, 'L2:b_ABP', rr).node.floor, 'L2');
  assert.strictEqual(C.nearest(G, 'L5:ent', rr).node.floor, 'L5');
  for (const p of C.placesOf(G)) assert.ok(C.route(G, 'L5:ent', p.id), 'unreachable place ' + p.id);
  const q = C.encodeList('HIST 101 · Week 5', ['B580 .A3', 'PR4034 .P7']);
  assert.deepStrictEqual(C.decodeList('?' + q), { title: 'HIST 101 · Week 5', calls: ['B580 .A3', 'PR4034 .P7'] });
}
console.log('Places & list tests passed');

// ---- Live catalog mapping ----
{
  const P = (o) => C.catalogPlace(o, D);
  assert.deepStrictEqual(P({ libraryName: 'Cooley Science Library', locationName: 'Stacks' }).status, 'elsewhere');
  assert.strictEqual(P({ libraryName: 'Case-Geyer Library', locationName: 'LASR' }).status, 'lasr');
  assert.strictEqual(P({ libraryName: 'Case-Geyer Library', locationName: 'Reference' }).node, 'L3:ref');
  assert.strictEqual(P({ libraryName: 'Case-Geyer Library', locationName: 'Course Reserves' }).node, 'L3:circ');
  assert.strictEqual(P({ libraryName: 'Case-Geyer Library', locationName: 'Preferred Stacks' }).kind, 'call');
  assert.strictEqual(P({ libraryName: 'Case-Geyer Library', locationName: 'Stacks', locationCode: 'STACKS' }).kind, 'call');
  assert.strictEqual(C.cleanCall('(PR4034 .P7 2003 )'), 'PR4034 .P7 2003');
  for (const n of D.catalogRules.filter((r) => r.node)) assert.ok(C.buildGraph(D, 0.1)[n.node], 'rule node exists: ' + n.node);
  const s = C.summarizeCopies([{ status: 'out', libraryName: 'Case-Geyer' }, { status: 'shelf', libraryName: 'Cooley Science Library' }, { status: 'shelf', libraryName: 'Case-Geyer', locationName: 'Stacks' }], D);
  assert.strictEqual(s.best.locationName, 'Stacks'); assert.strictEqual(s.onShelf, 2);
}
console.log('Live catalog tests passed');

// ---- Walking guide maths ----
{
  assert.strictEqual(C.angleDiff(10, 350), 20); assert.strictEqual(C.angleDiff(350, 10), -20);
  assert.strictEqual(C.angleDiff(180, 0), 180); assert.strictEqual(C.angleDiff(0, 180), 180); assert.strictEqual(C.angleDiff(90, 90), 0);
  // Walking: 2 steps a second for 10 s, at 50 samples a second, with a little noise -> about 20 steps
  const walk = (hz, amp, secs, noise) => { const det = C.makeStepDetector(); let n = 0, seed = 1; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5);
    for (let i = 0; i < secs * 50; i++) { const t = i * 20, g = 9.81 + amp * Math.sin(2 * Math.PI * hz * t / 1000) + noise * rnd(); if (det(0.3, g, 0.5, t)) n++; } return n; };
  const steps = walk(2, 2.2, 10, 0.4); assert.ok(steps >= 18 && steps <= 21, 'walking at 2 steps/s for 10 s counted ' + steps);
  assert.strictEqual(walk(2, 0, 10, 0.3), 0, 'standing still counts no steps');
  assert.ok(walk(8, 3, 10, 0.2) <= 34, 'shaking the phone is capped by the minimum gap between steps');
  // Compass: averaging across north stays near north, and jumpy readings lower the steadiness
  const f = C.makeHeadingFilter(); let r; for (let i = 0; i < 60; i++) r = f(i % 2 ? 358 : 2);
  assert.ok(Math.abs(C.angleDiff(r.heading, 0)) < 3, 'smoothing across north: ' + r.heading); assert.ok(r.steadiness > 0.9);
  const g = C.makeHeadingFilter(); for (let i = 0; i < 120; i++) r = g((i * 137) % 360);
  assert.ok(r.steadiness < 0.5, 'scattered readings are flagged as unsteady: ' + r.steadiness);
}
console.log('Walking guide tests passed');

// ---- Learning from walks ----
{
  const rows = [];
  // 30 walks on a hallway whose compass reads 12° clockwise of the map, a few wild ones mixed in
  for (let i = 0; i < 30; i++) rows.push({ leg: 'L3:a>L3:b', steps: 14, stepM: 0.7, dist: 10, off: 12 + ((i % 5) - 2), steady: 0.9, how: 'auto' });
  rows.push({ leg: 'L3:a>L3:b', steps: 14, stepM: 0.7, dist: 10, off: -150, steady: 0.95, how: 'auto' });
  // an aisle near steel shelving: arrow 25° further off, and people need 30% more distance
  for (let i = 0; i < 8; i++) rows.push({ leg: 'L2:x>L2:y', steps: 26, stepM: 0.7, dist: 14, off: 37, steady: 0.85, how: 'next' });
  // junk is ignored
  rows.push({ leg: 'not a leg', steps: 1, dist: 1 }, { leg: 'L3:a>L3:b', steps: 'x', dist: 5 }, null);
  const s = C.summarizeWalks(rows);
  assert.strictEqual(s.walks, 39);
  assert.ok(s.north && Math.abs(s.north.offset - 14) < 3, 'global compass offset ' + JSON.stringify(s.north));
  const aisle = s.legs.find((l) => l.leg === 'L2:x>L2:y');
  assert.ok(aisle && Math.abs(aisle.off - 23) < 4, 'aisle residual ' + JSON.stringify(aisle));
  assert.ok(aisle.scale > 1.2 && aisle.scale < 1.4, 'aisle distance scale ' + aisle.scale);
  assert.ok(!s.legs.find((l) => l.leg === 'L3:a>L3:b'), 'the main hallway needs no fix of its own');
  // too few walks: no suggestions
  const few = C.summarizeWalks(rows.slice(0, 4));
  assert.strictEqual(few.north, null); assert.strictEqual(few.legs.length, 0);
  // averaging across north
  assert.ok(Math.abs(C.angleDiff(C.circMean([358, 2, 359, 1]).mean, 0)) < 1);
}
console.log('Walk learning tests passed');
