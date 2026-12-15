'use strict';
const assert = require('node:assert/strict');
const MJ = require('../decision/rules/tiles');
const {orphans} = require('../decision/rules/opening');
const rules = require('../decision/rules/policy');
const kobalab = require('../decision/kobalab');
const Shoupai = require('../decision/vendor/majiang-core/shoupai');
const {xiangting_guoshi} = require('../decision/vendor/majiang-core/xiangting');
const start = {
  hand:'1459m1349p6s24675z', dora:'9p', round:'E', seat:'W', actions:['流局','过'],
  rivers:['','','1m','9s'], calls:['','','',''], melds:[], warnings:[],
  riichi:[false,false,false,false]
};
let count = 0;
function test(update, action, check=()=>{}) {
  const input = {...start,...update};
  const original = JSON.stringify(input);
  const advice = rules.advise(input);
  assert.deepEqual(kobalab.advise(input),advice);
  assert.equal(JSON.stringify(input),original);
  assert.equal(advice.ok,!!action,JSON.stringify(advice));
  if (action) assert.equal(advice.action, action, JSON.stringify(advice));
  check(advice);
  count++;
}
test({},'流局', a=>{
  assert.deepEqual(a.indices,[]);
  assert.equal(a.reason,'9种幺九无对，国士4向听，缺一索、九索、东、西');
  assert.deepEqual(a.doraNames,['一筒']);
  assert.equal(a.doraCount,1);
  assert.equal(a.tile,undefined);
});
test({actions:[]},'打', a=>assert.equal(a.declinedDraw,undefined));
test({hand:'19m19p19s1234z5678m'},'流局');
test({hand:'119m19p19s123z4567m'},'流局');
for (const [hand, route, shanten] of [
  ['119m19p19s1234z568m','国士无双',2],
  ['19m19p19s12345z346p','国士无双',2],
  ['19m19p19s123455z36s','国士无双',1],
  ['19m19p19s1234567z5p','国士无双',0],
  ['19m19p19s1234566z3p','国士无双',0],
  ['1199m1199p19s1123z','七对子',1]
]) {
  test({hand},'打', a=>{
    assert.equal(a.declinedDraw,true);
    assert.equal(a.route,route);
    assert.equal(a.shanten,shanten);
    assert.ok(a.yakuHint.includes(route));
    const kept = MJ.parse(hand);
    assert.equal(MJ.code(kept.splice(a.index,1)[0]),a.tile);
    if (route==='国士无双') assert.equal(orphans(kept).shanten,shanten);
    for (const engine of [rules,kobalab]) {
      const next = engine.advise({...start,hand,actions:[]});
      assert.deepEqual([next.index,next.tile],[a.index,a.tile]);
    }
  });
}
test({hand:'19m19p19s1234567z5p',actions:['流局','立直','过']},'打',a=>{
  assert.equal(a.declinedReach,true);
  assert.equal(a.kinds,13);
  assert.equal(a.total,36);
});
test({hand:'19m19p19s12345677z',actions:['流局','自摸','过']},'自摸');
test({hand:'19m19p19s123455z36s',actions:['流局','立直','过']},null);
test({actions:['流局','杠','过']},null);
test({hand:'19m19p19s12345555z',actions:['流局','杠','过']},'打',a=>{
  assert.equal(a.route,'国士无双');
  assert.equal(a.declinedDraw,true);
  assert.equal(a.declinedKan,true);
  assert.equal(a.tile,'5z');
});
test({hand:'19m19p19s12345677z'},null);
test({hand:'19m19p19s123455z36s',rivers:['','7z','7z','7z'],dora:'7z'},'流局',
  a=>assert.match(a.reason,/见尽/));
test({hand:'19m19p19s123455z36s',rivers:['','7z','7z','7z'],dora:'4s'},'打',
  a=>assert.equal(a.total,5));
test({hand:'19m19p19s123455z3s',actions:['碰','过'],rivers:['','','','5z'],last:{seat:3,tile:'5z'}},
  '过',a=>assert.match(a.reason,/国士/));
test({hand:'19m19p19s123455z3s',actions:[]},'等待',a=>assert.match(a.yakuHint,/发、中/));
test({hand:'19m19p19s123455z36s',actions:[],rivers:['','7z','7z','7z'],dora:'7z'},'打',
  a=>assert.ok(a.shanten>2 && !a.yakuHint?.includes('国士')));
for (const patch of [
  {hand:'11119999m19p19s12z'}, {hand:'19m19p19s1234567z'}, {actions:['流局']},
  {rivers:['1s','','','']}, {rivers:['','','','12s']}, {calls:['','','333s','']},
  {actions:['吃','流局','过']}, {last:{seat:3,tile:'9s'}}, {dora:'9p3s'},
  {actions:['立直','流局','过']}, {warnings:[{kind:'count'}]},
  {riichi:[true,false,false,false]}, {warnings:[{kind:'hand',seat:0,indices:[4]}]}
]) test(patch,null);
const five = {hand:'2344456m234p456s',dora:'2s',actions:['吃','碰','杠','荣和','过'],
  rivers:['4z','6z','4z1m','1s4m'], last:{seat:3,tile:'4m'}};
test(five,'荣和',a=>assert.equal(a.tile,'4m'));
test({...five,last:{seat:3,tile:'9p'},rivers:['','','','9p']},null);
let checked=0;
for (let mask=0;mask<8192;mask++) {
  const terms=MJ.TERMS.filter((_,i)=>mask & (1<<i));
  if (terms.length<9) continue;
  for (const pair of [false,true]) {
    const hand=pair ? [...terms,terms[0]] : terms.slice();
    for (let i=0;hand.length<14;i++) hand.push(i+1);
    const foreign=new Shoupai(hand.map(t=>MJ.code(t).split('').reverse().join('')));
    const shape=orphans(hand);
    assert.equal(shape.kinds,terms.length);
    assert.equal(shape.pair,pair);
    assert.equal(shape.shanten,xiangting_guoshi(foreign));
    checked++;
  }
}
console.log(count+' opening and win scenarios, '+checked+' kokushi cross-checks passed.');
