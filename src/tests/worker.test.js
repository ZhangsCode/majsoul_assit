'use strict';
const {spawnSync}=require('node:child_process');
const path=require('node:path');
const assert=require('node:assert/strict');
const MJ=require('../decision/rules/tiles');
const calls=require('../decision/rules/calls');
const base={hand:'234p1z3m',melds:['666z','234m','789p'],dora:'5z',rivers:['','','',''],riichi:[false,false,false,false]};
const danger={...base,riichi:[false,false,true,false],rivers:['','','2p','']};
const tenpai={hand:'123m456p789s45m11z1p',actions:['立直'],dora:'4z'};
const msg=(a,m)=>assert.match(a.message,m);
const waiting={...base,hand:'234p1z'};
const north={hand:'38m159p12566s145z',dora:'3z',rivers:['','9s','6s',''],calls:['','222z','',''],seat:'W',round:'E',actions:['碰','过'],last:{seat:2,tile:'6s'}};
const nineKan={hand:'67m123579999p662s',dora:'3z5s',rivers:['144z85s89m12s2m47s6z','9s8p83s4z236p3s1z6p36z1m4p','6s2m47z2m2p589s3z7m3p9s5m9s','1p87s97m1z8p17z3s218p1s1m1s'],calls:['','222z333m','','5555z'],round:'E',seat:'W',actions:['杠','过'],warnings:[{kind:'river',seat:2,indices:[1,4]}]};
const san={hand:'234599m234p4s222z2s',melds:[],round:'E',seat:'W',rivers:['1s154z7s','50s4p6s','77s86p54s','6z9m3z9s4z8s'],calls:['','','678m',''],riichi:[false,false,false,false],dora:'3z',actions:['立直','过']};
const locked={hand:'30m222444p345s22z4p',riichi:[true,false,false,false],actions:['杠','过'],remaining:35,dora:'2s'};
const skipKan=a=>{
  assert.equal(a.action,'过'); assert.equal(a.declinedKan,true);
  assert.deepEqual(a.indices,[]); assert.equal(a.tile,undefined);
};
const cases=[
  [locked,a=>{assert.equal(a.action,'暗杠');assert.equal(a.tile,'4p');assert.deepEqual(a.indices,[5,6,7,13]);assert.deepEqual(a.waitNames,['四万']);}],
  [{...locked,hand:'11123456m789p45s1m'},a=>{skipKan(a);assert.match(a.kanReason,/听口/);}],
  [{...locked,hand:'11123456m789p22z1m'},a=>assert.equal(a.ok,false)],
  [{...locked,hand:'11123456m789p22z1m',actions:['自摸','杠','过']},a=>assert.equal(a.action,'自摸')],
  [{...locked,hand:'30m222555p345s22z0p'},a=>{assert.equal(a.action,'暗杠');assert.equal(a.tile,'0p');}],
  [{...locked,hand:'30m222055p345s22z5p'},a=>{assert.equal(a.action,'暗杠');assert.equal(a.tile,'5p');}],
  [{...locked,hand:'30m444p345s22z4p',melds:['2222p'],concealedKan:[true],dora:'2s1s'},a=>assert.equal(a.action,'暗杠')],
  [{...locked,hand:'30m444p345s22z4p',melds:['222p'],concealedKan:[false]},a=>assert.equal(a.ok,false)],
  [{...locked,riichi:[true,false,true,false]},skipKan],
  [{...locked,warnings:[{kind:'river',seat:3,indices:[1]}]},skipKan],
  [{...locked,rivers:['4m','','','']},skipKan],
  [{...locked,rivers:['','4444m','','']},skipKan],
  [{...locked,remaining:null},skipKan],
  [{...locked,dora:''},skipKan],
  [{...locked,remaining:0},a=>assert.equal(a.ok,false)],
  [{...locked,actions:['碰','杠','过']},a=>assert.equal(a.ok,false)],
  [{...locked,actions:[]},a=>msg(a,/已立直/)],
  [{...locked,hand:'30m2224444p345s22z'},a=>assert.equal(a.ok,false)],
  [san,a=>{assert.equal(a.tile,'5m');assert.equal(a.action,'立直');assert.equal(a.yakuHint,'保留三色同顺');assert.deepEqual(a.waitNames,['三索']);}],
  [{...san,actions:[]},a=>{assert.equal(a.tile,'5m');assert.equal(a.action,'打');assert.equal(a.yakuHint,'保留三色同顺');}],
  [{...san,dora:'1z'},a=>{assert.equal(a.tile,'5m');assert.equal(a.action,'打');assert.equal(a.declinedReach,true);}],
  [{...san,dora:'4m'},a=>{assert.equal(a.tile,'2m');assert.equal(a.doraLoss,0);}],
  [{...san,riichi:[false,true,false,false],rivers:['','2m','','']},a=>{assert.equal(a.tile,'2m');assert.equal(a.risk,'现物');}],
  [nineKan,a=>{assert.equal(a.action,'打');assert.equal(a.tile,'2s');assert.equal(a.shanten,1);assert.equal(a.total,9);assert.equal(a.kinds,4);assert.equal(a.declinedKan,true);assert.equal(a.kanReason,'杠后少1张进张');}],
  [{...nineKan,actions:[]},a=>assert.equal(a.declinedKan,undefined)],
  [{...nineKan,riichi:[false,false,true]},a=>{assert.equal(a.declinedKan,true);assert.match(a.kanReason,/立直/);}],
  [{...nineKan,left:0},a=>assert.match(a.kanReason,/牌山/)],
  [{hand:'111123m456p77s67s5z',actions:['杠','过','立直']},a=>{assert.equal(a.action,'立直');assert.equal(a.declinedKan,true);assert.match(a.kanReason,/退1向听/);}],
  [north,a=>{assert.deepEqual(a.doraNames,['北']);assert.equal(a.doraCount,1);assert.equal(a.action,'过');}],
  [{...north,actions:[]},a=>{assert.deepEqual(a.doraNames,['北']);assert.equal(a.doraCount,1);assert.equal(a.action,'等待');}],
  [{...north,actions:[],hand:north.hand+'4z'},a=>{assert.deepEqual(a.doraNames,['北']);assert.equal(a.doraCount,2);assert.equal(a.doraLoss,0);}],
  [{...north,actions:[],hand:north.hand+'0s'},a=>{assert.deepEqual(a.doraNames,['北']);assert.equal(a.doraCount,2);assert.equal(a.doraLoss,0);}],
  [{...north,actions:[],hand:north.hand+'0s',warnings:[{kind:'dora'}]},a=>{assert.deepEqual(a.doraNames,[]);assert.equal(a.doraCount,1);assert.equal(a.partial,true);}],
  [{...north,warnings:[{kind:'dora'}]},a=>{assert.deepEqual(a.doraNames,[]);assert.equal(a.doraCount,0);assert.equal(a.partial,true);}],
  [{...north,dora:'9z'},a=>{assert.deepEqual(a.doraNames,[]);assert.equal(a.doraCount,0);assert.equal(a.partial,true);}],
  [{...base,dora:'5z2m'},a=>{assert.deepEqual(a.doraNames,['发','三万']);assert.equal(a.doraCount,5);assert.equal(a.doraLoss,1);assert.equal(a.doraReason,'切宝牌多1张进张');}],
  [{...base,dora:'5z2m2m'},a=>{assert.deepEqual(a.doraNames,['发','三万','三万']);assert.equal(a.doraCount,7);assert.equal(a.doraLoss,2);}],
  [{...tenpai,dora:'9p'},a=>{assert.equal(a.action,'立直');assert.equal(a.doraLoss,1);assert.equal(a.doraReason,'保留宝牌会退向听');}],
  [waiting,a=>{assert.equal(a.action,'等待');assert.deepEqual(a.indices,[]);assert.equal(a.total,3);assert.match(a.reason,/东/);}],
  [{...waiting,riichi:[true]},a=>msg(a,/已立直/)],
  [{...waiting,actions:['过']},a=>msg(a,/等待摸牌/)],
  [{...waiting,actions:['立直']},a=>msg(a,/等待摸牌/)],
  [{...waiting,actions:['荣和','过']},a=>assert.equal(a.action,'荣和')],
  [{...waiting,rivers:['1z']},a=>assert.match(a.reason,/振听/)],
  [{...waiting,calls:['','111z','',''],history:{ordered:true,events:[
    {step:1,kind:'discard',seat:0,tiles:'1z',tsumogiri:null},
    {step:2,kind:'call',seat:1,tiles:'111z',source:0,taken:'1z'}
  ]}},a=>{assert.equal(a.total,0);assert.equal(a.partial,false);}],
  [{...tenpai,calls:['','123m','',''],history:{ordered:true,events:[
    {step:1,kind:'discard',seat:0,tiles:'3m',tsumogiri:null},
    {step:2,kind:'call',seat:1,tiles:'123m',source:0,taken:'3m'}
  ]}},a=>{assert.equal(a.action,'打');assert.equal(a.total,6);assert.match(a.reason,/振听/);}],
  [{...waiting,rivers:['','111z']},a=>{assert.equal(a.total,0);assert.match(a.reason,/空听/);}],
  [{...waiting,rivers:['','1111z']},a=>{assert.equal(a.partial,true);assert.equal(a.total,3);}],
  [{...waiting,rivers:['','11z'],warnings:[{kind:'river',seat:1,indices:[0]}]},a=>{assert.equal(a.partial,true);assert.equal(a.total,2);}],
  [{...waiting,warnings:[]},a=>assert.equal(a.partial,false)],
  [{...waiting,hand:'789m45p22z',melds:['345s','456m'],dora:'1z',seat:'W',round:'E'},a=>assert.match(a.reason,/缺役/)],
  [{...waiting,hand:'234p2z',melds:['111z','234m','789p'],seat:'S',round:'E'},a=>assert.doesNotMatch(a.reason,/缺役/)],
  [{...waiting,hand:'234p2z',melds:['111z','234m','789p'],seat:'S',round:'W'},a=>assert.match(a.reason,/缺役/)],
  [{...waiting,hand:'19m19s19p1234567z',melds:[]},a=>{assert.equal(a.total,38);assert.equal(a.kinds,13);}],
  [{...waiting,hand:'235p1z'},a=>{assert.equal(a.shanten,1);assert.match(a.reason,/进张/);}],
  ['bad json',a=>assert.equal(a.ok,false)],
  [{},a=>assert.equal(a.ok,false)],
  [base,a=>{assert.equal(a.action,'打');assert.equal(a.tile,'3m');assert.equal(a.index,4);assert.equal(a.total,3);assert.equal(a.partial,false);} ],
  [{...base,hand:'234p1z'},a=>assert.equal(a.action,'等待')],
  [{...base,hand:'234p11z'},a=>msg(a,/完成/)],
  [{...base,hand:'234p11z',actions:['自摸','过']},a=>assert.equal(a.action,'自摸')],
  [{...base,hand:'234p1z',actions:['荣和','碰','过'],last:{seat:2,tile:'1z'}},a=>assert.equal(a.action,'荣和')],
  [{...base,hand:'234p1z',actions:['荣和','过'],last:null},a=>assert.equal(a.action,'荣和')],
  [{...base,riichi:[true]},a=>msg(a,/立直/)],
  [{...base,warnings:[{kind:'hand',seat:0,indices:[2]}]},a=>assert.equal(a.ok,false)],
  [{...base,hand:'6666z1p'},a=>assert.equal(a.ok,false)],
  [{...base,calls:['666z']},a=>assert.equal(a.ok,false)],
  [{...base,rivers:['','','333m','']},a=>assert.equal(a.partial,true)],
  [{...base,calls:['','33p','','']},a=>assert.equal(a.partial,true)],
  [danger,a=>{assert.equal(a.safeIndex,0);assert.equal(a.safeName,'二筒');assert.equal(a.risk,'较高')}],
  [{...danger,warnings:[{kind:'river',seat:2,indices:[0]}]},a=>{assert.equal(a.partial,true);assert.equal(a.safeIndex,null);assert.equal(a.risk,'');}],
  [{...danger,rivers:['','','31m','']},a=>{assert.equal(a.risk,'现物');assert.equal(a.safeIndex,null);}],
  [{...danger,riichi:[false,true,true],rivers:['','2p','1z','']},a=>assert.equal(a.safeIndex,null)],
  [{...danger,riichi:[false,true,true],rivers:['','2p','2p','']},a=>assert.equal(a.safeIndex,0)],
  [{hand:'112233456m34p99s1m'},a=>assert.equal(a.index,13)],
  [tenpai,a=>{assert.equal(a.action,'立直');assert.equal(a.index,13)}],
  [{...tenpai,left:3},a=>assert.equal(a.action,'打')],
  [{...tenpai,remaining:3},a=>assert.equal(a.action,'打')],
  [{...tenpai,points:[900,49100,25000,25000]},a=>assert.equal(a.action,'打')],
  [{...tenpai,rivers:['3m']},a=>assert.equal(a.action,'打')],
  [{...tenpai,hand:'19m19s19p1234567z5p'},a=>assert.equal(a.action,'打')],
  [{hand:'1111z234678m67p99s',actions:['杠']},a=>{assert.equal(a.action,'暗杠');assert.deepEqual(a.indices,[0,1,2,3]);}],
  [{hand:'234678m67p99s1z',actions:['杠'],melds:['111z']},a=>{assert.equal(a.action,'加杠');assert.deepEqual(a.indices,[10]);}],
  [{hand:'1111z234678m67p99s',actions:['杠'],riichi:[false,true],rivers:['','1p']},a=>assert.equal(a.action,'打')],
  [{hand:'123456m789p345s11z',actions:['自摸'],riichi:[true]},a=>assert.equal(a.action,'自摸')],
  [{hand:'23478m22346p345s2z',dora:'5p',rivers:['1m89s','9s6p1z','1p8s4z2z7p','89m4p'],riichi:[false,false,true,false]},a=>{assert.equal(a.tile,'2z');assert.equal(a.risk,'现物');}],
];
{
  for (const s of [
    {hand:'66z123m345s78p339m',actions:['碰','过'],last:{seat:2,tile:'6z'},dora:'5z',rivers:['','','6z',''],warnings:[]},
    {hand:'66z123m345s78p339m',actions:['吃','过'],last:{seat:3,tile:'6p'},dora:'5z',rivers:['','','','6p']},
    {hand:'66z123m345s78p339m',actions:['碰','过'],last:null,dora:'5z'}
  ]) cases.push([s,a=>{
    const {doraCount,doraNames,strategy,...rest}=a;
    assert.deepEqual(rest,calls(s));
    if (a.ok) {assert.equal(doraCount,2);assert.deepEqual(doraNames,['发']);}
  }]);
}
const input=cases.map(([s],i)=>typeof s==='string'?s:JSON.stringify({version:1,id:i+1,state:s})).join('\r\n')+'\n';
const proc=spawnSync(process.execPath,[path.join(__dirname,'../decision/worker.js'),'rules'],{input,encoding:'utf8'});
assert.equal(proc.status,0,proc.stderr || String(proc.error));
const results=proc.stdout.trim().split('\n').map((s,i)=>{
  const reply=JSON.parse(s);
  assert.equal(reply.version,1);
  assert.equal(reply.id,typeof cases[i][0]==='string'?null:i+1);
  return reply.advice;
});
assert.equal(results.length,cases.length);
for(let i=0;i<results.length;i++){
  const row=results[i];
  try{
    cases[i][1](row);
    if(row.ok){
      assert.equal(row.strategy,'日麻规则');
      assert.ok(row.reason.length<=14);
      assert.ok(row.action);
      if(row.action==='暗杠'||row.action==='加杠')assert.equal(row.declinedKan,undefined);
      if(row.index!=null && row.index>=0 && ['打','暗杠','加杠','立直'].includes(row.action))assert.equal(MJ.code(MJ.parse(cases[i][0].hand)[row.index]),row.tile);
    }
  } catch(e){console.log('Failed scenario',i,cases[i][0],row);throw e;}
}
console.log('Passed',cases.length,'JSON Lines cases.');
