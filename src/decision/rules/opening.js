/* Four-player kyuushu kyuuhai. A visible offer establishes availability.
 * The threshold is a teaching heuristic, not a point/placement EV estimate.
 */
'use strict';
const MJ = require('./tiles');

function orphans(hand) {
  const own = new Uint8Array(34);
  for (const tile of hand) own[MJ.base(tile)]++;
  const missing = MJ.TERMS.filter(t => !own[t]);
  const pair = MJ.TERMS.some(t => own[t] >= 2);
  return {kinds:13 - missing.length, pair, missing, shanten:missing.length - Number(pair)};
}

function blocked(shape, input) {
  const publicTiles = [...(input.rivers || []), ...(input.calls || []), input.dora || ''];
  const visible = MJ.counts(publicTiles.flatMap(s => MJ.parse(s)));
  return shape.missing.some(t => visible[t] === 4);
}

function validOffer(s, buttons, hand, shape) {
  return hand.length === 14 && shape.kinds >= 9 && !s.last && !s.riichi?.[0] &&
    !s.melds?.length && !s.calls?.some(Boolean) && !s.rivers?.[0] &&
    !s.rivers?.some(r => MJ.parse(r).length > 1) && MJ.parse(s.dora || '').length <= 1 &&
    (!buttons.has('杠') || MJ.counts(hand).includes(4)) &&
    buttons.has('过') && [...buttons].every(k => ['流局','过','立直','杠'].includes(k));
}

function reason(shape) {
  return shape.kinds + '种幺九' + (shape.pair ? '有对' : '无对') + '，国士' +
    (shape.shanten ? shape.shanten + '向听' : '听牌');
}

function route(hand, row, dead) {
  // Check the kept tiles, since a throw can lose a unique terminal or a pair.
  const kept = hand.slice();
  if (row.tile !== null) kept.splice(kept.lastIndexOf(row.tile), 1);
  const shape = orphans(kept);
  if (!dead && shape.shanten === row.shanten) return '国士无双';
  const counts = MJ.counts(kept);
  const pairs = counts.filter(n => n >= 2).length;
  const distinct = counts.filter(n => n > 0).length;
  return 6 - pairs + Math.max(0, 7 - distinct) === row.shanten ? '七对子' : '普通型';
}

function hint(shape) {
  const names = shape.missing.map(MJ.name).join('、');
  if (!names) return '国士无双十三面听';
  return '国士无双缺' + names + (shape.pair ? '' : '，还需一对');
}

module.exports = {orphans, blocked, validOffer, reason, route, hint};
