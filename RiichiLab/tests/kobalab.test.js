'use strict';
const assert = require('node:assert/strict');
const rules = require('../decision/rules/policy');
const MJ = require('../decision/rules/tiles');
const alt = require('../decision/kobalab');
const s = {hand:'123m456p789s45m11z1p',dora:'4z',seat:'S',round:'E'};
const a = alt.advise(s);
assert.equal(a.reason,'按向听和进张选择');
assert.equal(a.tile,'1p');
assert.equal(a.index,13);
assert.equal(a.total,7);
assert.deepEqual(a.waitNames,['三万','六万']);
for (const state of [
  {...s,actions:['立直','过']},
  {...s,dora:''},
  {...s,riichi:[false,true,false,false],rivers:['','1p','','']},
  {...s,warnings:[{kind:'river',seat:3}]},
  {...s,hand:'234p1z',melds:['666z','234m','789p']},
  {...s,hand:'2240m6p23678s',melds:['444s'],rivers:['','','2m',''],last:{seat:2,tile:'2m'},actions:['碰','过']}
]) {
  assert.equal(alt.simpleDiscard(state),null);
  assert.deepEqual(alt.advise(state),rules.advise(state));
}

let seed=1242, checked=0, different=0;
function next(n) {
  seed=(Math.imul(1664525,seed)+1013904223)>>>0;
  return Math.floor(n*seed/4294967296);
}
for(let count=0; count<160; count++) {
  const wall=Array.from({length:136},(_,i)=>i%34);
  for(const rank of [4,13,22]) wall[rank]=34+Math.floor(rank/9);
  const draw=n=>Array.from({length:n},()=>wall.splice(next(wall.length),1)[0]);
  const hand=draw(14);
  const state={...s,hand:MJ.pack(hand),rivers:[0,1,2,3].map(()=>MJ.pack(draw(4))),dora:MJ.pack(draw(1))};
  const result=alt.simpleDiscard(state);
  if(!result) continue;
  const row=MJ.analyze(state).rows.find(r=>r.tile===hand[result.index]);
  assert.equal(MJ.code(row.tile),result.tile);
  assert.equal(row.shanten,result.shanten);
  assert.equal(row.total,result.total);
  assert.equal(row.uke.length,result.kinds);
  assert.equal(row.doraLoss,result.doraLoss);
  if(result.tile!==rules.advise(state).tile) different++;
  checked++;
}
assert.ok(checked>=145 && different>0);
console.log('Kobalab cross-checks:',checked,'ordinary hands,',different,'different choices.');
