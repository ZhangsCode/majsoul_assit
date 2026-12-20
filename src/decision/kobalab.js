/* Alternative, deliberately narrow policy for unopposed closed-hand discards.
 * Use the original Kobalab shanten and improving-tile routines. Defer complex
 * button, meld, defensive and uncertain states to the main rules engine.
 */
'use strict';
const Shoupai = require('./vendor/majiang-core/shoupai');
const {xiangting, tingpai} = require('./vendor/majiang-core/xiangting');
const MJ = require('./rules/tiles');
const {orphans} = require('./rules/opening');
const rules = require('./rules/policy');

const toCore = t => MJ.code(t).split('').reverse().join('');
const fromCore = str => MJ.parse(str[1] + str[0])[0];

function simpleDiscard(state) {
  const hand = MJ.parse(state.hand);
  if (hand.length !== 14 || state.melds?.length || state.calls?.[0] ||
      state.actions?.length || state.riichi?.some(Boolean) ||
      state.warnings?.length || !state.dora || state.last) return null;
  const ownCounts = MJ.counts(hand);
  if (orphans(hand).kinds >= 9) return null; // same plan after passing a draw offer
  if (ownCounts.includes(4)) return null; // do not count a fifth tile in unusual shapes
  if (xiangting(new Shoupai(hand.map(toCore))) < 0) return null;

  const rivers = (state.rivers || []).map(s => MJ.parse(s));
  const calls = (state.calls || []).slice(1).flatMap(s => MJ.parse(s));
  const indicators = MJ.parse(state.dora);
  if (indicators.length > 5) return null;
  const visible = hand.concat(rivers.flat(), calls, indicators);
  const seen = MJ.counts(visible);
  if ([34,35,36].some(red => visible.filter(t => t===red).length > 1)) return null;
  const own = MJ.ownDiscards(state, rivers[0] || []);
  const dora = indicators.map(MJ.nextDora);
  const bonus = t => Number(t >= 34) + dora.filter(b => b === MJ.base(t)).length;
  const rows = [...new Set(hand)].map(tile => {
    const index = hand.lastIndexOf(tile);
    const kept = hand.filter((_, i) => i !== index);
    const shape = new Shoupai(kept.map(toCore));
    const shanten = xiangting(shape);
    const waits = tingpai(shape).map(fromCore);
    const live = waits.filter(t => seen[t] < 4);
    const furiten = shanten===0 && waits.some(t => own.has(t) || t===MJ.base(tile));
    return {
      index, tile:MJ.code(tile), name:MJ.name(tile), shanten, furiten,
      kinds:live.length, total:live.reduce((n,t) => n+4-seen[t],0), doraLoss:bonus(tile),
      ...(shanten===0 ? {waitNames:live.map(MJ.name)} : {})
    };
  });
  // A ready but furiten hand cannot ron. Favor a live, non-furiten wait of
  // equal shanten before maximizing the raw number of improving tiles.
  const rank = (a,b) => a.shanten-b.shanten || Number(!a.total)-Number(!b.total) ||
    Number(a.furiten)-Number(b.furiten) || b.total-a.total ||
    a.doraLoss-b.doraLoss || b.kinds-a.kinds;
  rows.sort((a,b)=>rank(a,b) || b.index-a.index);
  const cutNote = require('./rules/cuts').cutTie(state, rows, rank, r=>MJ.parse(r.tile)[0], r=>r.kinds);
  const {furiten, ...best} = rows[0];
  const reason = !best.total ? '进张已见尽' : furiten ? '振听，仅可自摸' :
    rows.some(r => r.shanten===best.shanten && r.furiten && r.total>=best.total)
      ? '同向听，优先避振听' : '按向听和进张选择';
  return {ok:true, action:'打', ...best, reason:cutNote || reason, partial:false,
          doraNames:dora.map(MJ.name), doraCount:hand.reduce((n,t) => n+bonus(t),0)};
}

function advise(state) {
  try {
    const result = simpleDiscard(state);
    if (result) return {...result, strategy:'Kobalab 牌效'};
  } catch {
    // The main policy can recover from partial or inconsistent public data.
  }
  return rules.advise(state);
}
module.exports = {advise, simpleDiscard};
