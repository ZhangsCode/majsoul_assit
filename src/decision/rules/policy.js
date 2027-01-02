/* A single visible snapshot in, a recommendation or status out. */
'use strict';
const MJ = require('./tiles.js');
const {cutTie} = require('./cuts.js');
const opening = require('./opening.js');
const {winNow, scoreWaits, windCases} = require('./score.js');
const LEVEL = ['现物','较低','中等','较高'];
const fail = message => ({ok:false, message});

// Count what is in hand now, before the suggested call, kan or discard.
function bonuses(a) {
  return {doraNames:a.dora.map(MJ.name), doraCount:a.doraCount};
}

function lossNote(rows, danger) {
  const pick=rows[0];
  if (!pick.doraLoss) return '';
  // Rows are already sorted by the original policy. Compare with the highest
  // ranked discard that keeps every bonus, not an arbitrary worse alternative.
  const keep=rows.find(r=>r.doraLoss===0);
  if (!keep) return '切宝牌';
  if (keep.shanten>pick.shanten) return '保留宝牌会退向听';
  if (keep.total<pick.total) return '切宝牌多'+(pick.total-keep.total)+'张进张';
  if (keep.furiten && !pick.furiten) return '同等进张，切宝牌避振听';
  if (danger(keep)>danger(pick)) return '同等进张，宝牌较安全';
  return '切宝牌';
}

function victory(s, buttons, hand, melds, size) {
  const draw = size === 14 && buttons.has('自摸');
  if (!draw && !(size === 13 && buttons.has('荣和'))) return fail('请等待牌面稳定');
  // A recognized action button is the source of legality, including rare yaku.
  // Require a matching shape before associating it with a particular tile.
  const a = MJ.analyze({hand:s.hand, melds});
  if (draw ? a.shanten !== -1 : a.shanten !== 0) return fail('请核对和牌提示');
  let tile = draw ? hand.at(-1) : null;
  if (!draw && s.last?.tile) {
    const last = MJ.parse(s.last.tile);
    if (last.length!==1 || !a.rows[0].waits.some(w=>w.tile===MJ.base(last[0])))
      return fail('请核对和牌与来牌');
    tile=last[0];
  }
  return {ok:true, action:draw?'自摸':'荣和',
    tile:tile===null?'':MJ.code(tile), name:tile===null?'':MJ.name(tile),
    index:draw ? hand.length-1 : null, indices:draw?[hand.length-1]:[],
    shanten:-1, total:0, kinds:0, reason:'已满足和牌条件', risk:'', safeIndex:null, safeName:'',
    partial:tile===null || !!s.warnings?.length};
}

// Compare the pre-replacement-draw structure with the best ordinary discard.
// Never sacrifice shanten or ukeire just to open another indicator.
function recommendKan(input, hand, row, partial) {
  const candidates=[], declined=[];
  for (const x of new Set(hand.map(MJ.base))) {
    const indices=[];
    hand.forEach((t,i)=>{if (MJ.base(t)===x) indices.push(i);});
    const melds=[...input.melds];
    const group=melds.findIndex(m=>{
      const a=MJ.parse(m);
      return a.length===3 && a.every(t=>MJ.base(t)===x);
    });
    const concealed=indices.length===4;
    if (concealed && melds.length<4) melds.push(MJ.pack(indices.map(i=>hand[i])));
    else if (group>=0 && indices.length===1) melds[group]+=MJ.code(hand[indices[0]]);
    else continue;
    const after = MJ.analyze({...input, melds, hand:MJ.pack(hand.filter((_,i)=>!indices.includes(i)))}).rows[0];
    const why=after.shanten>row.shanten ? '杠后退'+(after.shanten-row.shanten)+'向听' :
      after.furiten ? '杠后振听，不能荣和' :
      !after.total ? '杠后进张已见尽' :
      after.shanten===row.shanten && after.total<row.total ? '杠后少'+(row.total-after.total)+'张进张' :
      after.shanten>1 ? '杠后仍有'+after.shanten+'向听' : '';
    if (why) {
      declined.push({shanten:after.shanten,total:after.total,kanReason:why});
      continue;
    }
    const index=indices.at(-1);
    candidates.push({ok:true, action:concealed?'暗杠':'加杠', tile:MJ.code(hand[index]),
      index,indices,name:MJ.name(x), shanten:after.shanten,total:after.total,kinds:after.uke.length,
      reason:after.shanten===0?'杠后仍听牌，补摸一次':'杠后保留进张，补摸一次',
      risk:'', safeIndex:null, safeName:'', partial});
  }
  const rank=(a,b)=>a.shanten-b.shanten || b.total-a.total;
  return candidates.sort(rank)[0] || {kanReason:declined.sort(rank)[0]?.kanReason || '请核对可杠的牌'};
}

function reach(s, input, row, hand, threats) {
  if (row.shanten!==0 || row.furiten || !row.total || (s.left!=null && s.left<4) || s.lastTile ||
      (s.points?.[0]!=null && s.points[0]<1000) ||
      input.melds.some((m,i)=>MJ.parse(m).length!==4 || !s.concealedKan?.[i])) return '';
  const keep=hand.slice();
  keep.splice(keep.lastIndexOf(row.tile),1);
  const outcomes=windCases(s).map(winds=>{
    const threshold=winds.seat==='E'?12000:8000;
    const minRon=Math.min(...row.uke.map(u=>winNow({...input,...winds,
      hand:MJ.pack([...keep,u.tile]),concealedKan:s.concealedKan},false)));
    return {high:minRon>=threshold, hasYaku:minRon>0};
  });
  if (outcomes.every(v=>v.high)) return '高打点，考虑默听';
  if (outcomes.every(v=>v.hasYaku)) {
    if (row.total<=2 || threats.length && row.total<5) return '待牌偏少，考虑默听';
    return '立直提高打点';
  }
  return outcomes.some(v=>v.hasYaku) ? '立直，风位待核' : '立直补役，争取荣和';
}

// Break only exact efficiency/safety ties. Compare visible, attainable scores
// weighted by remaining copies. This is a shape comparison, not an EV model.
function scoreTie(s,input,hand,rows,rank) {
  const first=rows[0];
  if (first.shanten!==0 || !first.total || first.furiten ||
      !['E','S','W','N'].includes(s.seat) || !['E','S','W','N'].includes(s.round)) return '';
  const same=rows.filter(r=>rank(first,r)===0);
  if (same.length<2) return '';
  const st={...input,round:s.round,seat:s.seat,concealedKan:s.concealedKan,rivers:[]};
  const closed=input.melds.every((m,i)=>MJ.parse(m).length===4 && s.concealedKan?.[i]);
  const reachPossible=closed && !s.lastTile && (s.left==null || s.left>=4) &&
    (s.points?.[0]==null || s.points[0]>=1000);
  function points(row) {
    const keep=hand.slice();
    keep.splice(keep.lastIndexOf(row.tile),1);
    let total=0;
    for (const u of row.uke) {
      const scored={...st,hand:MJ.pack(keep.concat(u.tile))};
      for (const declare of reachPossible ? [false,true] : [false]) {
        scored.riichi=[declare];
        total+=u.n*(winNow(scored,false)+winNow(scored,true));
      }
    }
    return total;
  }
  const values=new Map(same.map(r=>[r,points(r)]));
  same.sort((x,y)=>values.get(y)-values.get(x));
  rows.splice(0,same.length,...same);
  const top=same[0];
  const weaker=same.filter(r=>values.get(r)<values.get(top));
  if (!weaker.length) return '';
  const descriptions=r=>scoreWaits(st,r).filter(v=>r.uke.some(u=>u.tile===v.tile));
  const ours=descriptions(top), others=weaker.flatMap(descriptions);
  for (const y of ['三色同顺','一气通贯','三色同刻','清一色','混一色','七对子','二杯口','一杯口',
    '纯全带幺九','混全带幺九','对对和','三暗刻','小三元','平和','断幺九','役牌','场风','自风']) {
    const includes=w=>w.ron.includes(y) && w.tsumo.includes(y);
    if (ours.length && ours.every(includes) && !others.some(w=>w.ron.includes(y)||w.tsumo.includes(y)))
      return '保留'+y;
  }
  return '同等进张，打点更高';
}

// Waiting information is purely structural. No index is offered on a 13-tile turn.
function waiting(s, input, row, partial) {
  const ready=row.shanten===0;
  const picks=ready ? row.uke : row.uke.slice().sort((a,b)=>b.n-a.n);
  const names=picks.slice(0,2).map(u=>MJ.name(u.tile)).join('、')+(picks.length>2?'等':'');
  let reason;
  if (!row.total) reason=ready?'空听，待牌已见尽':'当前进张已见尽';
  else if (!ready) reason='进张有'+names;
  else if (row.furiten || s.furiten) reason='振听，待'+names;
  else {
    // When the winds are missing, do not infer yakuhai from a default seat.
    const known=['E','S','W','N'];
    const canScore=known.includes(s.seat) && known.includes(s.round) &&
      !input.melds.some((m,i)=>MJ.parse(m).length===4 && s.concealedKan?.[i]==null);
    let prefix='待牌';
    if (canScore) {
      const scorer={...input,seat:s.seat,round:s.round,concealedKan:s.concealedKan,rivers:[]};
      const ron=picks.filter(u=>winNow({...scorer,hand:input.hand+MJ.code(u.tile)},false)>0);
      if (!ron.length) prefix='荣和缺役，待';
      else if (ron.length<picks.length) prefix='部分无役，待';
    }
    reason=prefix+names;
  }
  return {ok:true,action:'等待',indices:[],shanten:row.shanten,total:row.total,kinds:row.uke.length,partial,reason};
}

// A riichi hand has no free discard. A real self-draw kan menu is a
// separate decision, even when the client handles all ordinary draws.
function lockedKan(s, buttons, hand, melds, size) {
  if (!buttons.has('杠')) return fail('已立直，停止提示');
  if (size!==14 || s.last || buttons.size!==2 || !buttons.has('过') ||
      melds.some((m,i)=>MJ.parse(m).length!==4 || s.concealedKan?.[i]!==true) ||
      s.lastTile || s.left===0 || MJ.parse(s.dora||'').length>=5)
    return fail('复核立直后暗杠');
  const index=hand.length-1, drawn=hand[index], x=MJ.base(drawn);
  const indices=hand.map((t,i)=>MJ.base(t)===x ? i : -1).filter(i=>i>=0);
  if (indices.length!==4) return fail('复核立直后摸牌');
  const group=MJ.pack(indices.map(i=>hand[i]));
  const rest=MJ.pack(hand.filter(t=>MJ.base(t)!==x));
  const before=MJ.analyze({hand:MJ.pack(hand.slice(0,-1)),melds}).rows[0];
  if (before.shanten!==0 || !before.waits.length || before.waits.some(w=>w.tile===x))
    return fail('复核立直听口与自摸');
  const pass=reason=>({ok:true,action:'过',indices:[],reason,declinedKan:true,kanReason:reason});
  if (s.riichi.slice(1).some(Boolean)) return pass('他家也立直，避免增加杠宝牌');
  if (s.warnings?.length || !s.dora || !Number.isInteger(s.left))
    return pass('信息待核，立直后不杠');
  let after;
  try { after=MJ.analyze({...s,hand:rest,melds:[...melds,group]}); }
  catch { return pass('可见牌待核，立直后不杠'); }
  const row=after.rows[0];
  if (row.shanten!==0 || row.waits.length!==before.waits.length ||
      row.waits.some((w,i)=>w.tile!==before.waits[i].tile))
    return pass('听口不一致，立直后不杠');
  if (!row.total || row.furiten) return pass('待牌已见尽或振听，立直后不杠');
  return {ok:true,action:'暗杠',tile:MJ.code(drawn),name:MJ.name(x),indices,index,
    shanten:0,kinds:row.uke.length,total:row.total,waitNames:row.uke.map(w=>MJ.name(w.tile)),
    reason:'立直后听口不变，暗杠补摸',...bonuses(after)};
}

function advise(s) {
  if (!s || typeof s.hand !== 'string' || !s.hand) return fail('未读到手牌');
  if (Number.isInteger(s.remaining)) s = {...s, left:s.remaining, lastTile:s.remaining===0};
  const hand = MJ.parse(s.hand), melds = s.melds ?? [];
  if (!Array.isArray(melds) || melds.length > 4) return fail('请核对副露');
  const size = hand.length + 3 * melds.length;
  if (size !== 13 && size !== 14) return fail('手牌数量不完整');
  if (s.riichi != null && !Array.isArray(s.riichi)) return fail('请核对立直状态');
  const warnings = s.warnings || [];
  if (warnings.some(w=>w.kind==='hand' || (w.kind==='meld' && w.seat===0)))
    return fail('请核对手牌与副露');
  const fixed = hand.concat(...melds.map(MJ.parse));
  const key = a => [...a].sort((a,b)=>a-b).join(',');
  if (s.calls?.[0] && key(MJ.parse(s.calls[0])) !== key(fixed.slice(hand.length)))
    return fail('自家副露不一致');
  const buttons = new Set(Array.isArray(s.actions) ? s.actions : []);
  if (buttons.has('荣和') || buttons.has('自摸')) return victory(s,buttons,hand,melds,size);
  if (s.riichi?.[0]) return lockedKan(s,buttons,hand,melds,size);
  const offer = buttons.has('流局');
  const shape = !melds.length ? opening.orphans(hand) : null;
  if (offer && (!shape || !opening.validOffer(s,buttons,hand,shape))) return fail('复核九种九牌条件');
  if (size===13) {
    if (buttons.has('吃') || buttons.has('碰') || buttons.has('杠')) {
      let dora=warnings.some(w=>w.kind==='dora')?'':s.dora || '';
      let info;
      try { info=MJ.analyze({hand:s.hand,melds,dora}); }
      catch {
        dora='';
        info=MJ.analyze({hand:s.hand,melds});
      }
      const response=require('./calls.js')({...s,dora});
      return response.ok ? {...response,...bonuses(info)} : response;
    }
    if (buttons.size) return fail('等待摸牌');
  }
  if (buttons.has('吃') || buttons.has('碰')) return fail('请等待牌面稳定');
  let partial = warnings.length > 0;
  const rivers = [], calls = ['','','',''], riichi = [false,false,false,false];
  const uncertain = new Set();
  // Keep only positively identified public tiles. Never guess a hand index.
  for (let i=0;i<4;i++) {
    const w = warnings.filter(m => m.kind==='river' && m.seat===i);
    let r;
    try { r = MJ.parse(s.rivers?.[i] ?? ''); }
    catch { r = []; partial = true; }
    if (r.length > 24) { r = []; partial = true; }
    const omit = new Set();
    for (const issue of w) {
      if (!issue.indices?.length) { r = []; break; }
      for (const k of issue.indices) omit.add(k);
    }
    rivers.push(r.filter((_,k)=>!omit.has(k)));
    if (!i) continue;
    riichi[i] = !!s.riichi?.[i];
    if (!warnings.some(m => m.kind==='meld' && m.seat===i)) {
      try {
        const tiles = MJ.parse(s.calls?.[i] ?? '');
        calls[i] = MJ.pack(tiles);
        if (riichi[i] && tiles.length && tiles.length % 4) uncertain.add(i);
      } catch { partial = true; }
    }
  }
  let dora = '';
  if (!warnings.some(w=>w.kind==='dora')) {
    try {
      const tiles = MJ.parse(s.dora ?? '');
      if (tiles.length <= 5) dora = MJ.pack(tiles);
    } catch { partial = true; }
  }
  if (!dora) partial = true;
  // If visible counts contradict each other, do not infer a safe tile from
  // any suspect instance of that face in any river.
  const exposed = fixed.concat(...calls.map(MJ.parse), MJ.parse(dora), ...rivers);
  const counts = Array(37).fill(0), invalid = new Set();
  for (const t of exposed) {
    if (++counts[MJ.base(t)] > 4 || (t>=34 && ++counts[t]>1)) invalid.add(MJ.base(t));
  }
  if (invalid.size) {
    partial = true;
    for (let i=0;i<4;i++) rivers[i] = rivers[i].filter(t => !invalid.has(MJ.base(t)));
  }
  const input = {hand:s.hand, melds, rivers:rivers.map(MJ.pack), calls, riichi, dora, history:s.history};
  let a;
  try { a = MJ.analyze(input); }
  catch {
    partial = true;
    // A malformed public meld or indicator must not invalidate a sound
    // concealed hand. Keep own meld validation strict on every attempt.
    input.calls = ['','','',''];
    try { a = MJ.analyze(input); }
    catch {
      input.dora = '';
      try { a = MJ.analyze(input); }
      catch { return fail('手牌或副露有误'); }
    }
  }
  if (a.shanten < 0) return fail('牌形已完成');
  const special = shape && shape.kinds >= 9;
  const dead = special && opening.blocked(shape,input);
  // A missing terminal with four public copies can never complete kokushi.
  // Recalculate the best alternative, including its actual improving tiles.
  if (dead) a = MJ.analyze(input,{allowKokushi:false});
  if (offer && buttons.has('立直') && a.rows[0].shanten !== 0) return fail('复核立直选项');
  if (offer && (a.rows[0].shanten > 2 || !a.rows[0].total)) {
    if (buttons.has('立直') || warnings.length || invalid.size) return fail('复核九种九牌与可见牌');
    const missing = shape.missing.map(MJ.name).join('、');
    return {ok:true, action:'流局', indices:[], partial, ...bonuses(a),
      reason:dead ? '国士缺牌已见尽，建议流局' : opening.reason(shape) + (missing ? '，缺' + missing : '')};
  }
  const threats = [1,2,3].filter(i=>riichi[i]);
  const reliable = threats.every(i=>rivers[i].length && !uncertain.has(i));
  if (!reliable) partial = true;
  if (size===13) {
    const result = waiting(s,input,a.rows[0],partial);
    if (special && !dead && shape.shanten === a.shanten && a.shanten <= 2)
      result.yakuHint = opening.hint(shape);
    return {...result,...bonuses(a)};
  }
  // When several opponents have declared, "现物" requires safety against
  // all of them. Use the highest individual risk, never a probability.
  const danger = r => reliable && threats.length ?
    Math.max(...threats.map(i=>r.risks[i-1].level)) : 0;
  const rank=(x,y) => x.shanten-y.shanten || y.total-x.total ||
    Number(x.furiten)-Number(y.furiten) || danger(x)-danger(y) || x.doraLoss-y.doraLoss;
  const rows = a.rows.sort(rank);
  let yakuHint=scoreTie(s,input,hand,rows,rank);
  const cutNote = !partial && !special && !buttons.size &&
    cutTie(s, rows, rank, r=>r.tile, r=>r.uke.length);
  const row = rows[0];
  const route = special && row.shanten <= 2 ? opening.route(hand,row,dead) : '';
  if (route === '国士无双') {
    const kept = hand.slice();
    kept.splice(kept.lastIndexOf(row.tile),1);
    yakuHint = opening.hint(opening.orphans(kept));
  }
  if (offer && route !== '国士无双') yakuHint = '保留' + route + '，' + opening.reason(shape);
  let kanReason='';
  if (buttons.has('杠') && (offer || route==='国士无双')) kanReason='保留特殊牌型，先不杠';
  else if (buttons.has('杠')) {
    if (s.left===0 || s.lastTile) kanReason='牌山已空，不能补摸';
    else if (MJ.parse(input.dora).length>=5) kanReason='已有四杠，不能再杠';
    else if (threats.length) kanReason='他家立直，开杠可能助攻';
    else {
      const kan = recommendKan(input,hand,row,partial);
      if (kan.ok) return {...kan,...bonuses(a)};
      kanReason=kan.kanReason;
    }
  }
  const reachReason=buttons.has('立直') && !(offer && route==='国士无双') ?
    reach(s,input,row,hand,threats) : '';
  const action = reachReason.startsWith('立直') ? '立直' : '打';
  const risk = reliable && threats.length ? LEVEL[danger(row)] : '';
  const safe = danger(row)>0 ? rows.find(r=>!danger(r)) : null;
  const tied = rows.filter(r=>r.shanten===row.shanten && r.total===row.total);
  const reason = reachReason || cutNote || (row.furiten ? '振听，仅可自摸' :
    row.total===0 ? '注意进张已见尽' :
    risk==='现物' ? '保留进张，兼顾防守' :
    tied.some(r=>r.furiten) ? '同等进张，避免振听' :
    tied.some(r=>r.doraLoss>row.doraLoss) ? '同等进张，多留宝牌' :
    tied.some(r=>danger(r)>danger(row)) ? '同等进张，风险较低' :
    row.shanten===0 ? '保持听牌，待牌最宽' :
    '同向听下进张最宽');
  return {ok:true, action, tile:MJ.code(row.tile), index:hand.lastIndexOf(row.tile),
    name:MJ.name(row.tile), shanten:row.shanten, total:row.total, kinds:row.uke.length,
    reason, risk, safeIndex:safe ? hand.lastIndexOf(safe.tile) : null,
    safeName:safe ? MJ.name(safe.tile) : '', partial,...bonuses(a),
    doraLoss:row.doraLoss, doraReason:lossNote(rows,danger),
    ...(row.shanten===0 ? {waitNames:row.uke.map(u=>MJ.name(u.tile))} : {}),
    ...(yakuHint ? {yakuHint} : {}),
    ...(offer && action==='打' ? {declinedDraw:true,route} : {}),
    ...(row.shanten===0 && buttons.has('立直') && action==='打' ? {declinedReach:true} : {}),
    ...(kanReason ? {declinedKan:true,kanReason} : {})};
}


module.exports = {advise};
