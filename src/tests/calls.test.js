const assert=require('node:assert/strict');
const MJ=require('../decision/rules/tiles.js');
const f=require('../decision/rules/calls.js');
let passed=0;
const sample=(hand,tile,actions=['碰','过'],opts={})=>({hand,actions,riichi:[false,false,false,false],calls:['','','',''],seat:'S',round:'E',rivers:['','','',tile],dora:'8s',last:{seat:3,tile},...opts});
const test=(expected,s,indices)=>{
  const saved=JSON.stringify(s), ret=f(s);
  assert.equal(JSON.stringify(s),saved);
  assert.equal(ret.ok,!!expected,JSON.stringify(ret));
  if(expected) {
    assert.equal(ret.action,expected,JSON.stringify(ret));
    assert.ok(s.actions.includes(ret.action));
    if (indices) assert.deepEqual(ret.indices,indices);
    assert.ok(ret.reason.length<=14 && typeof ret.partial==='boolean');
    assert.ok(ret.total>=ret.kinds && ret.shanten>=0);
    if (expected==='吃' || expected==='碰') {
      const remaining=MJ.parse(s.hand).filter((_,idx)=>!ret.indices.includes(idx));
      const next=MJ.parse(ret.followTile);
      assert.equal(next.length,1);
      assert.ok(remaining.includes(next[0]));
      assert.equal(ret.followName,MJ.name(next[0]));
    } else {
      assert.equal(Object.hasOwn(ret,'followTile'),false);
      assert.equal(Object.hasOwn(ret,'followName'),false);
    }
  } else assert.ok(ret.message.length<22);
  passed++;
  return ret;
};
const basic=sample('123m345p2267s155z','5z');
const first=test('碰',basic,[11,12]);
assert.equal(first.total,7);
assert.equal(first.kinds,2);
assert.equal(first.shanten,0);
assert.equal(first.partial,false);
test('过',sample('123m345p2267s133z','3z'),[]);
test('碰',sample('123m345p2267s133z','3z',undefined,{seat:'W'}));
test('过',sample('123m345p2267s133z','3z',undefined,{seat:null,round:null}));
test('过',{...basic,riichi:[false,true,false,false],rivers:['','9p','','5z']});
test('碰',{...basic,riichi:[false,true,false,false],rivers:['','1z','','5z']});
test('过',{...basic,riichi:[false,true,true,false],rivers:['','1z','1z','5z']});
test('过',{...basic,rivers:['5s','','','5z']});
test('过',{...basic,left:0});
test('过',{...basic,last:null});
test(null,{...basic,actions:['碰'],last:null});
test(null,{...basic,actions:['杠','过']});
test(null,{...basic,actions:['过']});
test(null,{...basic,actions:['荣和','碰']});
test(null,{...basic,riichi:[true,false,false,false]});
test(null,{...basic,warnings:[{kind:'hand',seat:0,indices:[0]}]});
test(null,{...basic,warnings:[{kind:'river',seat:3,indices:[0]}]});
test(null,{...basic,rivers:['','','','4z']});
test(null,{...basic,rivers:['','55z','','5z']});
test(null,{...basic,hand:'123m456p'});
test(null,{...basic,hand:'123m456p!11s123p11z'});
test('碰',{...basic,warnings:[{kind:'dora'}]});
const chow=sample('45m345p2267345s1z','3m',['吃','过']);
assert.equal(test('吃',chow,[0,1]).name,'三四五万');
assert.equal(test('吃',{...chow,hand:'40m345p2267345s1z'},[0,1]).name,'三四赤五万');
test(null,{...chow,rivers:['','3m','',''],last:{seat:1,tile:'3m'}});
test(null,{...chow,hand:'45m345p2267345s1z',rivers:['','','','1m'],last:{seat:3,tile:'1m'}});
const kan=sample('23m2267s1555z','5z',['杠','碰','过'],{melds:['345p']});
test('杠',kan,[7,8,9]);
test('过',{...kan,actions:['碰','过']});
test('过',{...kan,riichi:[false,true,false,false]});
test('过',sample('123m345p2267s555z','5z',['杠','碰','过']));
const actual=test('吃',{hand:'235567m444p2347s',melds:[],rivers:['4z','6z','4z1m','1s4m'],
  calls:['','','',''],riichi:[false,false,false,false],dora:'2s',
  actions:['吃','过'],last:{seat:3,tile:'4m'}},[0,1]);
assert.equal(actual.name,'二三四万');
assert.equal(actual.followTile,'7s');
assert.equal(actual.followName,'七索');
assert.equal(actual.shanten,0);
assert.equal(actual.total,6);
assert.equal(actual.kinds,2);
const post=MJ.analyze({hand:'5567m444p234s',melds:['234m'],rivers:['4z7s','6z','4z1m','1s'],dora:'2s'});
assert.deepEqual(post.rows[0].uke.map(t=>[MJ.code(t.tile),t.n]),[['5m',2],['8m',4]]);
console.log(passed+' call, pass, legality and data validation scenarios passed.');
