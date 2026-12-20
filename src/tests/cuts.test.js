'use strict';
const assert = require('node:assert/strict');
const rules = require('../decision/rules/policy');
const kobalab = require('../decision/kobalab');
const events = [
  [1,'2z',true], [2,'1z',false], [3,'3z',false], [0,'9p',true], [1,'4z',true],
].map(([seat,tiles,tsumogiri],i)=>({step:i+1,kind:'discard',seat,tiles,tsumogiri}));
const state = {hand:'123m456p789s17m123z',dora:'1p',rivers:['9p','24z','1z','3z'],
  history:{ordered:true,events}};
for (const engine of [rules,kobalab]) {
  const result=engine.advise(state);
  assert.equal(result.tile,'2z');
  assert.match(result.reason,/下家连续摸切/);
  assert.ok(result.safeIndex==null);
  for (const history of [
    {ordered:false,events},
    ...[false,null].map(v=>({ordered:true,events:[...events.slice(0,-1),{...events.at(-1),tsumogiri:v}]})),
    ...['call','kan'].map(kind=>({ordered:true,events:[...events,{step:6,seat:1,kind,tiles:'444p'}]})),
  ]) {
    const fallback=engine.advise({...state,history});
    assert.notEqual(fallback.tile,'2z');
    for (const field of ['kinds','shanten','total','doraLoss'])
      assert.equal(result[field],fallback[field]);
  }
  for (const change of [{dora:'1z'},{riichi:[false,false,true,false]},
      {warnings:[{kind:'river',seat:1,indices:[1]}]}]) {
    const withCuts=engine.advise({...state,...change});
    const without=engine.advise({...state,...change,history:null});
    assert.equal(withCuts.tile,without.tile);
    assert.doesNotMatch(withCuts.reason,/连续摸切/);
  }
}
console.log('Cut tie breakers OK');
