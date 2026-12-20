/* Local explanations for a validated model choice. Re-evaluate that exact
 * action, including its follow-up tile. Never reuse metrics for another move. */
'use strict';
const MJ = require('./rules/tiles');
const rules = require('./rules/policy');
const {groupName} = require('./rules/calls');
const {base, parse, name, pack, analyze} = MJ;
const risk = ['现物', '较低', '中等', '较高'];

function afterCall(s, reply, hand) {
  const removed = reply.indices.map(i=>hand[i]);
  const remaining = hand.filter((_,i)=>!reply.indices.includes(i));
  const melds = s.melds.slice(), rivers = s.rivers.slice();
  let group = removed;
  if (['吃','碰','杠'].includes(reply.action)) {
    const who = s.last.seat;
    const river = parse(rivers[who]), tile = river.pop();
    if (MJ.code(tile)!==s.last.tile) throw new Error('source');
    rivers[who] = pack(river);
    group = removed.concat(tile);
  }
  if (reply.action==='加杠') {
    const ix = melds.findIndex(g=>parse(g).length===3 && parse(g).every(t=>base(t)===base(removed[0])));
    if (ix<0) throw new Error('pon');
    melds[ix] += pack(removed);
  } else {
    melds.push(pack(group.slice().sort((x,y)=>base(x)-base(y))));
  }
  const next = analyze({...s,hand:pack(remaining),melds,rivers});
  reply.name = reply.tile ? name(removed[0]) : groupName(group);
  return reply.followTile ? next.rows.find(r=>MJ.code(r.tile)===reply.followTile) : next.rows[0];
}

function advise(s, proposal) {
  const fallback = note => ({...rules.advise(s),strategy:'日麻规则',strategyNote:note});
  if (!proposal) return {ok:false,message:'模型未返回建议'};
  if (proposal.delegate) return fallback(proposal.delegate);
  const origin = proposal.strategy
    ? {strategy:proposal.strategy, strategyNote:proposal.strategyNote || ''}
    : {strategy:'JianYangAI', predictions:proposal.predictions||{}};
  if (proposal.waiting) return {...rules.advise(s),...origin};
  const reply = {...proposal.choice,...origin};
  if (reply.action==='自摸' || reply.action==='荣和') {
    const check = rules.advise(s);
    if (!check.ok || check.action!==reply.action || check.tile!==reply.tile)
      return fallback('和牌复核');
    return {...check,...origin,reason:reply.reason};
  }
  if (reply.action==='流局') return reply;
  const stats = analyze(s), hand = parse(s.hand);
  if (stats.shanten<0) return fallback('和牌复核');
  reply.doraNames = stats.dora.map(name);
  reply.doraCount = stats.doraCount;
  let row;
  if (reply.action==='过') {
    row = stats.rows[0];
  } else if (reply.action==='打' || reply.action==='立直') {
    row = stats.rows.find(r=>MJ.code(r.tile)===reply.tile);
    if (!row || (reply.action==='立直' && (row.shanten!==0 || !row.total || row.furiten))) {
      return fallback('立直听口复核');
    }
    const threats = [1,2,3].filter(i=>s.riichi[i]);
    if (threats.length) {
      const danger = r => Math.max(...threats.map(i=>r.risks[i-1].level));
      reply.risk = risk[danger(row)];
      const safe = stats.rows.find(r=>danger(r)===0);
      if (danger(row)>0 && safe) {
        reply.safeIndex = hand.lastIndexOf(safe.tile);
        reply.safeName = name(safe.tile);
      }
    }
    reply.name = name(row.tile);
    reply.doraLoss = row.doraLoss;
    if (row.doraLoss) reply.doraReason = '此选择会切出宝牌';
    if (row.furiten) reply.reason += '，注意振听';
  } else {
    row = afterCall(s,reply,hand);
    if (!row) return fallback('鸣牌后舍牌复核');
  }
  if (row.shanten===0) reply.waitNames = row.uke.map(u=>name(u.tile));
  return {...reply, shanten:row.shanten,total:row.total,kinds:row.uke.length};
}

module.exports = {advise};
