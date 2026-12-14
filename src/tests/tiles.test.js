'use strict';
const assert = require('node:assert/strict');
const MJ = require('../decision/rules/tiles.js');
const {parse, base, code, name, pack, analyze, shanten} = MJ;
const key = t => parse(t)[0];
const row = (r, t) => r.rows.find(row => row.tile === key(t));
const all = Array.from({length:37}, (_, i) => i);
assert.deepEqual(parse(pack(all)), all);
for (const t of all) {
  assert.equal(key(code(t)), t);
  assert.ok(name(t));
}
assert.deepEqual(parse('123m0p1z'), [0, 1, 2, 35, 27]);
assert.deepEqual(parse('1m2M 3p、4s，1z'), [0, 1, 11, 21, 27]);
assert.throws(() => parse('8z'));
assert.throws(() => parse('0z'));
assert.throws(() => parse('456'));
assert.equal(shanten('123m123p123s11122z'), -1);
assert.equal(shanten('223344m6677p55s11z'), -1);
assert.equal(shanten('1111m2266p3355s11z'), 1);
assert.equal(shanten('19m19p19s1234567z'), 0);
assert.equal(shanten('19m19p19s12345677z'), -1);
assert.equal(shanten('19m19p19s1234566z'), 0);
assert.equal(shanten('123m123p123s1111z'), 1);  // no fifth copy in the concealed hand
assert.equal(shanten('99p', 4), -1);
const state = {hand:'234p1z3m', melds:['666z','234m','789p'], dora:'5z'};
const example = analyze({...state, calls:['666z234m789p', '', '', '123m']});
assert.equal(example.shanten, 0);
assert.equal(example.doraCount, 3);
assert.deepEqual(example.dora, [32]);
assert.equal(example.rows[0].tile, key('3m'));
assert.equal(row(example,'3m').total, 3);
assert.equal(row(example,'1z').total, 1);
assert.equal(row(analyze(state),'1z').total, 2);
assert.throws(() => analyze({...state, rivers:['66z']}));
assert.doesNotThrow(() => analyze({...state, calls:['', '123m555z456s111m']}));
assert.throws(() => analyze({...state, calls:['', '123m555z456s111m111p']}));
assert.throws(() => analyze({...state, melds:['123z','234m','789p']}));
assert.throws(() => analyze({...state, calls:['','11122s']}));
assert.throws(() => analyze({...state, dora:'111222p'}));
assert.throws(() => analyze({...state, hand:'23456p1z3m'}));
assert.throws(() => analyze({...state, hand:'00p1s1z3m'}));
assert.throws(() => analyze({...state, hand:'111p1z3m', rivers:['11p']}));
assert.doesNotThrow(() => analyze({...state, melds:['6666z','423m','987p']}));
const red = analyze({hand:'055m123p234s345s11z', dora:'4m4m9s4z7z'});
assert.deepEqual(red.dora, parse('55m1s15z'));
assert.equal(red.doraCount, 9);
assert.equal(row(red,'0m').doraLoss, 3);
assert.equal(row(red,'5m').doraLoss, 2);
assert.equal(row(red,'5m').total, row(red,'0m').total);
const orphans = analyze({hand:'19m19p19s1234567z'});
assert.equal(orphans.rows.length, 1);
assert.equal(orphans.rows[0].tile, null);
assert.equal(orphans.rows[0].total, 39);
assert.equal(orphans.rows[0].uke.length, 13);
assert.deepEqual(orphans.rows[0].risks, []);
const seven = analyze({hand:'1122m5577p44s113z'});
assert.deepEqual(seven.rows[0].waits, [{tile:29,n:3}]);
const dead = analyze({hand:'789m6678p234789s', rivers:['6p', '6p', '99p', '9p']});
assert.equal(dead.rows[0].furiten, true);
assert.deepEqual(dead.rows[0].waits, [{tile:14,n:0},{tile:17,n:1}]);
assert.deepEqual(dead.rows[0].uke, [{tile:17,n:1}]);
assert.equal(row(analyze({hand:'789m66789p234789s'}),'9p').furiten,true);
const honorQuad = analyze({hand:'1z', melds:['111z','234m','123p','789s']});
assert.equal(honorQuad.shanten,1);
const risk = row(analyze({hand:'159m567p12789s123z', rivers:['','5m','28m','2m']}),'5m');
assert.deepEqual(risk.risks.map(r => r.level), [0, 1, 2]);
const wall = row(analyze({hand:'159m567p12789s123z', rivers:['','222m','2m','']}),'1m');
assert.ok(wall.risks.every(r => r.reason.includes('壁')));
const round = analyze({hand:'123456789m123p11z', rivers:['','4m','6m','7m']});
for (let k = 1; k < round.rows.length; k++) {
  const a = round.rows[k-1], b = round.rows[k];
  assert.ok(a.shanten < b.shanten || a.shanten === b.shanten && a.total >= b.total);
}

// Independent checker. Try every possible pair, then remove groups from the lowest remaining tile.
function winning(tiles, open) {
  const c = Array(34).fill(0);
  for (const t of tiles) if (++c[t] > 4) return false;
  if (!open && c.filter(n=>n===2).length === 7) return true;
  if (!open && [0,8,9,17,18,26,27,28,29,30,31,32,33].every(i=>c[i]) && c.includes(2)) return true;
  function divide() {
    const i = c.findIndex(n=>n>0);
    if (i===-1) return true;
    if (c[i]>=3) {
      c[i] -= 3;
      const ok = divide();
      c[i] += 3;
      if (ok) return true;
    }
    if (i<27 && i%9 < 7 && c[i+1] && c[i+2]) {
      c[i]--; c[i+1]--; c[i+2]--;
      const ok = divide();
      c[i]++; c[i+1]++; c[i+2]++;
      if (ok) return true;
    }
    return false;
  }
  for (let i=0; i<34; i++) if(c[i]>=2) {
    c[i]-=2;
    const ok=divide();
    c[i]+=2;
    if(ok) return true;
  }
  return false;
}
let seed = 5927;
function rand(n) {
  seed = (Math.imul(1664525,seed)+1013904223)>>>0;
  return Math.floor(n*seed/4294967296);
}
function structuralWaits(tiles, open) {
  const waits=[];
  for(let i=0;i<34;i++) if(winning(tiles.concat(i), open)) waits.push(i);
  return waits;
}
const cases = 1000;
console.time('Independent structural checks');
for (let i=0;i<cases;i++) {
  const open = i%5;
  let tiles;
  do {
    const pair = rand(34);
    tiles = [pair,pair];
    for(let m=open;m<4;m++) {
      if(rand(2)) {
        const t = rand(34);
        tiles.push(t,t,t);
      } else {
        const t = rand(3)*9+rand(7);
        tiles.push(t,t+1,t+2);
      }
    }
  } while(!winning(tiles,open));
  assert.equal(shanten(tiles,open), -1);
  tiles.splice(rand(tiles.length),1);
  assert.equal(shanten(tiles,open), 0);
  if (!open) {
    const r = analyze({hand:pack(tiles)});
    assert.deepEqual(r.rows[0].waits.map(x => x.tile), structuralWaits(tiles,0));
  }
  // Replace one tile. The starting tenpai shape means the answer can only be 0 or 1.
  tiles.splice(rand(tiles.length),1);
  let draw;
  do {draw = rand(34);} while(tiles.filter(t=>t===draw).length===4);
  tiles.push(draw);
  const oracle = structuralWaits(tiles,open).length ? 0 : 1;
  assert.equal(shanten(tiles,open), oracle, pack(tiles));
}
console.timeEnd('Independent structural checks');
console.log('All edge cases and 1000 independent randomized samples passed');
