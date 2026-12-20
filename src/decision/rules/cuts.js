/* The last tie-breaker for non-ready, non-riichi positions only.
 * Consecutive draw cuts indicate an unchanged hand, not tenpai. Prefer
 * a face in that player's own river. Never enlarge the safe tile set. */
'use strict';
const {parse, base} = require('./tiles');

function cutTie(state, rows, rank, face, kinds) {
  const first = rows[0], log = state.history;
  if (!log?.ordered || !Array.isArray(log.events) || !first || first.shanten <= 0 ||
      !first.total || state.riichi?.some(Boolean) || state.warnings?.length ||
      state.actions?.length || !state.rivers || !state.dora) return '';
  const ties = rows.filter(r => !rank(first, r) && kinds(r) === kinds(first));
  if (ties.length < 2) return '';
  const runs = [0,0,0,0];
  let step = 0;
  for (const e of log.events) {
    if (e.step <= step || e.riichi) return '';
    step = e.step;
    if (!e.seat) continue;
    if (e.kind === 'discard' && e.tsumogiri === true) runs[e.seat]++;
    else runs[e.seat] = 0;
  }
  const focus = [1,2,3].filter(i=>runs[i]>=2);
  if (!focus.length) return '';
  const rivers = focus.map(i=>new Set(parse(state.rivers[i] || '').map(base)));
  const covers = r => focus.filter((_,j)=>rivers[j].has(base(face(r))));
  const prior = covers(first);
  const best = ties.find(r=>covers(r).length===focus.length);
  if (!best || best===first || prior.length===focus.length) return '';
  rows.splice(rows.indexOf(best),1);
  rows.unshift(best);
  const seats = focus.map(i=>['','下家','对家','上家'][i]).join('、');
  return '同等进张，'+seats+'连续摸切且曾打过此牌';
}

module.exports = {cutTie};
