/* Single-decision riichi training. This module receives visible, labelled data
 * only. It neither discovers action buttons nor interacts with a game. */
'use strict';
const MJ = require('./tiles.js');
const opening = require('./opening.js');
const {winNow, windCases} = require('./score.js');
const {parse,pack,base,name,analyze}=MJ;
const fail=message=>({ok:false,message});
const winds=['E','S','W','N'], labels=['自家','下家','对家','上家'];
const sorted=tiles=>tiles.slice().sort((a,b)=>base(a)-base(b)||b-a);
const four=fn=>[0,1,2,3].map(fn);
const without=(tiles,k)=>tiles.filter((_,i)=>i!==k);
function groupName(group) {
  const a=sorted(group), first=base(a[0]);
  if (first>=27) return name(first).repeat(a.length);
  return a.map(t=>(t>=34?'赤':'')+'一二三四五六七八九'[base(t)%9]).join('')+'万筒索'[Math.floor(first/9)];
}
function choices(hand,tile,seat,allowed) {
  const got=base(tile), found=[], seen=new Set();
  const matches=b=>hand.map((t,i)=>base(t)===b?i:-1).filter(i=>i>=0);
  function add(action,indices,forbid) {
    const key=action+sorted(indices.map(i=>hand[i])).join(',');
    if (seen.has(key)) return;
    seen.add(key);
    const group=sorted([...indices.map(i=>hand[i]),tile]);
    found.push({action,indices:indices.slice().sort((a,b)=>a-b),group,forbid:new Set(forbid)});
  }
  const same=matches(got);
  if (allowed.has('杠') && same.length===3) add('杠',same,[]);
  if (allowed.has('碰')) {
    for (let i=0;i<same.length;i++) for (let j=i+1;j<same.length;j++) add('碰',[same[i],same[j]],[got]);
  }
  if (seat===3 && got<27 && allowed.has('吃')) {
    for (let k=0;k<=2;k++) {
      const start=got-k;
      if (got%9-k<0 || got%9-k>6) continue;
      const [x,y]=[start,start+1,start+2].filter(t=>t!==got);
      // Kuikae bans: same face, and the other end of a two-sided sequence.
      const forbid=[got];
      if (k===0 && got%9<=5) forbid.push(got+3);
      if (k===2 && got%9>=3) forbid.push(got-3);
      for (const i of matches(x)) for (const j of matches(y)) add('吃',[i,j],forbid);
    }
  }
  return found;
}
// A non-ready hand needs a concrete open yaku plan. These are intentionally
// conservative criteria. Upon reaching tenpai, score each live wait instead.
function plan(tiles,groups,round,seat) {
  const all=tiles.concat(...groups).map(base);
  const value=new Set([31,32,33]);
  for (const w of [round,seat]) if (winds.includes(w)) value.add(27+winds.indexOf(w));
  for (const t of value) if (all.filter(x=>x===t).length>=3 &&
    (tiles.filter(x=>base(x)===t).length>=3 || groups.some(g=>g.every(x=>base(x)===t)))) return '役牌';
  if (all.every(t=>t<27 && t%9!==0 && t%9!==8)) return '断幺';
  if (new Set(all.filter(t=>t<27).map(t=>Math.floor(t/9))).size<=1)
    return all.every(t=>t>=27)?'字一色':all.some(t=>t>=27)?'混一色':'清一色';
  if (groups.every(g=>g.every(x=>base(x)===base(g[0])))) {
    const n=new Array(34).fill(0);
    for (const t of tiles) n[base(t)]++;
    if (groups.length+n.filter(k=>k>=2).length>=5) return '对对和';
  }
  return '';
}
function liveWaits(state,rest,row) {
  if (row.furiten || !row.total) return [];
  // Unknown winds must never create a free yakuhai from default scoring winds.
  // Requiring success for each common unknown assignment rules this out.
  const alternatives=windCases(state);
  const scorer={melds:state.melds,concealedKan:state.concealedKan,dora:state.dora};
  return row.uke.filter(({tile})=>{
    scorer.hand=pack([...rest,tile]);
    return alternatives.every(w=>winNow({...scorer,...w},false)>0);
  });
}
function respond(s) {
  if (!s || !Array.isArray(s.actions)) return fail('未识别鸣牌按钮');
  const allowed=new Set(s.actions);
  if (!['吃','碰','杠'].some(x=>allowed.has(x))) return fail('未识别鸣牌按钮');
  if (s.riichi?.[0] || allowed.has('荣和') || allowed.has('自摸')) return fail('请确认和牌状态');
  const warnings=s.warnings || [];
  if (warnings.some(w=>w.kind==='count')) return fail('同一牌面超过四张，正在复核');
  if (warnings.some(w=>w.kind==='hand' || (w.kind==='meld' && w.seat===0)))
    return fail('请核对手牌和副露');
  const hand=parse(s.hand), melds=s.melds??[];
  if (!Array.isArray(melds) || hand.length+3*melds.length!==13 || melds.length>=4) return fail('请核对鸣牌前张数');
  const groups=melds.map(parse);
  if (s.calls?.[0] && pack(sorted(parse(s.calls[0])))!==pack(sorted(groups.flat()))) return fail('请核对自家副露');
  const rivers=four(i=>parse(s.rivers?.[i]??'')), riichi=four(i=>!!s.riichi?.[i]);
  const calls=four(i=>i?s.calls?.[i]??'':'');
  const dora=warnings.some(w=>w.kind==='dora')?'':s.dora||'';
  let partial=!!warnings.length || !dora || !winds.includes(s.seat) || !winds.includes(s.round)
    || ![s.riichi,s.calls,s.rivers].every(a=>Array.isArray(a) && a.length===4);
  const src={hand:s.hand,melds,rivers:rivers.map(pack),calls,riichi,dora,round:s.round,seat:s.seat,
    concealedKan:s.concealedKan,history:s.history};
  const before=analyze(src).rows[0];
  let source='';
  function pass(reason) {
    if (!allowed.has('过')) return fail(reason);
    return {ok:true,action:'过',indices:[],name:'不鸣牌',shanten:before.shanten,
      total:before.total,kinds:before.uke.length,reason,partial,source};
  }
  const from=s.last?.seat;
  if (![1,2,3].includes(from) || !s.last?.tile) {
    partial=true;
    return pass('来牌未确认，先不鸣');
  }
  const last=parse(s.last.tile);
  if (last.length!==1 || rivers[from].at(-1)!==last[0]) return fail('刚打出的牌与牌河不符');
  if (warnings.some(w=>w.kind==='river' && w.seat===from && (!w.indices?.length ||
      w.indices.includes(rivers[from].length-1)))) return fail('没看清'+labels[from]+'刚打的牌');
  source=labels[from]+'打'+name(last[0]);
  const opts=choices(hand,last[0],from,allowed);
  if (!opts.length) return fail('鸣牌按钮与来牌不符');
  if (before.shanten===0) return pass('已听牌，保留原听口');
  if (!groups.length && before.shanten <= 2) {
    const shape = opening.orphans(hand);
    if (shape.shanten === before.shanten && !opening.blocked(shape,src))
      return pass('保持门清，继续做国士无双');
  }
  const threats=[1,2,3].filter(i=>riichi[i]);
  if (threats.length>1 || threats.some(i=>!rivers[i].length || warnings.some(w=>w.kind==='river' && w.seat===i)))
    return pass('已有立直，谨慎防守');
  if (s.left===0 || s.lastTile) return pass('牌山已空，不能鸣牌');
  // Move the called tile from the river to the new meld exactly once.
  rivers[from].pop();
  const candidates=[];
  let faster=false, risk=false, dead=false;
  for (const opt of opts) {
    const kan=opt.action==='杠';
    if (kan && (threats.length || parse(dora).length>=5 || s.left===1)) continue;
    const handAfter=hand.filter((_,i)=>!opt.indices.includes(i));
    const after={...src,hand:pack(handAfter),rivers:rivers.map(pack),melds:[...melds,pack(opt.group)]};
    const existing=groups.concat([opt.group]), analysis=analyze(after);
    for (const row of analysis.rows) {
      if (!kan && opt.forbid.has(base(row.tile))) continue;
      if (row.shanten>before.shanten || (!kan && row.shanten>=before.shanten)) continue;
      faster=true;
      if (threats.length && (row.shanten!==0 || !threats.every(i=>rivers[i].some(t=>base(t)===base(row.tile))))) {
        risk=true; continue;
      }
      const rest=kan ? handAfter : without(handAfter,handAfter.indexOf(row.tile));
      const yaku=plan(rest,existing,s.round,s.seat);
      const uke=row.shanten===0 ? liveWaits(after,rest,row) : row.uke;
      const total=uke.reduce((n,x)=>n+x.n,0);
      if (!total || row.furiten) { dead=true; continue; }
      if (row.shanten>0 && (!yaku || row.shanten>2 || (row.shanten===2 && yaku!=='役牌'))) continue;
      // A daiminkan opens an extra indicator. Prefer it only near tenpai
      // with a guaranteed yaku and no identified riichi threats.
      if (kan && (row.shanten>1 || (row.shanten!==0 && yaku!=='役牌') ||
        (row.shanten===before.shanten && (!groups.length || total<before.total)))) continue;
      const reason=threats.length?'可打现物，鸣后有役听牌':
        kan?'有役，近听可补摸':row.shanten===0?'鸣后有役可听牌':
        yaku==='役牌'?'役牌成刻，推进向听':yaku+'路线，推进向听';
      candidates.push({action:opt.action,indices:opt.indices,name:groupName(opt.group),
        ...(kan ? {} : {followTile:MJ.code(row.tile),followName:name(row.tile)}),
        shanten:row.shanten,total,kinds:uke.length,reason,loss:row.doraLoss,reds:opt.group.filter(t=>t>=34).length});
    }
  }
  candidates.sort((a,b)=>a.shanten-b.shanten || a.loss-b.loss || b.total-a.total ||
    Number(a.action==='杠')-Number(b.action==='杠') || b.reds-a.reds);
  if (!candidates.length) return pass(risk || threats.length?'对手立直，优先防守':
    !faster?'鸣牌不能降低向听数':dead?'有役听口少或振听':'鸣后役种不稳');
  const {loss,reds,...pick}=candidates[0];
  return {ok:true,...pick,partial,source};
}
module.exports=function(state) {
  try { return respond(state); }
  catch { return fail('请核对来牌与牌面'); }
};
module.exports.groupName=groupName;
