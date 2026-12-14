'use strict';
const MJ = require('./tiles.js');
const Core = {
  Shoupai: require('../vendor/majiang-core/shoupai'),
  rule: require('../vendor/majiang-core/rule'),
  Util: require('../vendor/majiang-core/hule')
};
const rules = Core.rule({'役満パオあり': false});
const CN = {
  '門前清自摸和':'门前清自摸和', 'ダブル立直':'双立直', '一発':'一发', '河底撈魚':'河底捞鱼',
  '嶺上開花':'岭上开花', '槍槓':'抢杠', '一盃口':'一杯口', '二盃口':'二杯口',
  '三色同順':'三色同顺', '一気通貫':'一气通贯', '混全帯幺九':'混全带幺九', '七対子':'七对子',
  '対々和':'对对和', '三槓子':'三杠子', '混老頭':'混老头', '純全帯幺九':'纯全带幺九',
  '国士無双十三面':'国士无双十三面', '国士無双':'国士无双', '四暗刻単騎':'四暗刻单骑',
  '緑一色':'绿一色', '清老頭':'清老头', '四槓子':'四杠子', '純正九蓮宝燈':'纯正九莲宝灯',
  '九蓮宝燈':'九莲宝灯', 'ドラ':'宝牌', '赤ドラ':'赤宝牌', '裏ドラ':'里宝牌'
};
function label(y) {
  const str = CN[y.name] || y.name.replace('場風 ', '场风·').replace('自風 ', '自风·').replace('翻牌 ', '役牌·').replace('東','东').replace('發','发');
  return str + (y.fanshu === '**' ? '（双倍）' : typeof y.fanshu === 'number' && str.includes('宝牌') && y.fanshu > 1 ? '×' + y.fanshu : '');
}
function wind(w) {
  const idx = ['E','S','W','N'].indexOf(w);
  if (idx < 0) throw new Error('计分需要明确的场风和自风');
  return idx;
}
function pai(tile) {
  const c = MJ.code(tile);
  return c[1] + c[0];
}
function prep(state, tiles) {
  const groups = (state.melds || []).map((g, i) => {
    const a = MJ.parse(g).sort((a,b) => MJ.base(a)-MJ.base(b) || a-b);
    const s = pai(a[0])[0];
    if (a.some(t => pai(t)[0] !== s)) throw new Error('副露花色不一致');
    const concealed = a.length === 4 && state.concealedKan?.[i];
    const m = Core.Shoupai.valid_mianzi(s + a.map(t => pai(t)[1]).join('') + (concealed ? '' : '-'));
    if (!m) throw new Error('副露牌形有误');
    return m;
  });
  if (tiles.length + 3 * groups.length !== 13) throw new Error('待和手牌须为 13 张');
  const hand = Core.Shoupai.fromString([tiles.map(pai).join(''), ...groups].join(','));
  const riichi = !!(hand.menqian && state.riichi?.[0]);
  const param = Core.Util.hule_param({
    rule:rules, zhuangfeng:wind(state.round), menfeng:wind(state.seat),
    lizhi:riichi ? state.doubleRiichi ? 2 : 1 : 0, yifa:riichi && !!state.ippatsu,
    baopai:MJ.parse(state.dora || '').map(pai),
    fubaopai:riichi ? MJ.parse(state.ura || '').map(pai) : null
  });
  return (tile, tsumo) => {
    const p = pai(tile);
    const flags = {...param.hupai, lingshang:tsumo && !!state.rinshan, qianggang:!tsumo && !!state.chankan,
      tianhu:tsumo && !!state.firstDraw && groups.length === 0 ? (param.menfeng === 0 ? 1 : 2) : 0,
      haidi:state.lastTile && !(tsumo ? state.rinshan : state.chankan) ? (tsumo ? 1 : 2) : 0};
    return Core.Util.hule(tsumo ? hand.clone().zimo(p) : hand, tsumo ? null : p+'+', {...param, hupai:flags});
  };
}
function describe(s) {
  if (!s) return '牌形未完成';
  if (!s.defen) return '无役，不能和牌';
  const h = s.fanshu, y = s.damanguan;
  const title = y ? (y > 1 ? y + ' 倍役满' : '役满') :
    h >= 13 ? '累计役满' : h >= 11 ? '三倍满' : h >= 8 ? '倍满' : h >= 6 ? '跳满' :
    h >= 5 || s.fu * (2 ** (h + 2)) >= 2000 ? '满贯' : '';
  const amount = y ? title : s.fu + '符 ' + h + '番' + (title ? ' ' + title : '');
  return s.defen + ' 点 · ' + amount + ' · ' + s.hupai.map(label).join('、');
}
const scoreWaits = (state, row) => {
  if (!row?.waits?.length) return [];
  const tiles = MJ.parse(state.hand);
  const shown = tiles.concat(...(state.melds||[]).map(MJ.parse), ...(state.rivers||[]).map(s=>MJ.parse(s || '')),
    ...(state.calls||[]).slice(1).map(s=>MJ.parse(s || '')), MJ.parse(state.dora || ''));
  if (row.tile != null) {
    const k = tiles.indexOf(row.tile);
    if (k < 0) throw new Error('手牌不含该候选舍牌');
    tiles.splice(k, 1);
  }
  const score = prep(state, tiles);
  return row.waits.map(({tile, n}) => {
    const red = [4,13,22].indexOf(tile);
    const availableRed = red !== -1 && n > 0 && !shown.includes(34 + red);
    const onlyRed = availableRed && shown.filter(t=>t===tile).length === 3;
    function value(tsumo) {
      if (!tsumo && row.furiten) return '振听，不能荣和';
      const plain = score(tile, tsumo);
      let text = describe(plain);
      if (availableRed) {
        const aka = score(34+red, tsumo);
        if (onlyRed) text = '仅赤五 · ' + describe(aka);
        else if (aka?.defen && aka.defen !== plain?.defen) text += '（赤五 ' + aka.defen + ' 点）';
      }
      return n === 0 ? '已见尽 · 理论 ' + text : text;
    }
    return {tile, ron:value(false), tsumo:value(true)};
  });
};
const winNow = (state, tsumo = true) => {
  try {
    const tiles = MJ.parse(state.hand);
    const tile = tiles.pop();
    const score = prep(state, tiles);
    if (!tsumo && (state.rivers?.[0] || state.furiten)) {
      if (state.furiten) return 0;
      const own = MJ.parse(state.rivers[0]).map(MJ.base);
      if (own.length && MJ.analyze({hand:MJ.pack(tiles),melds:state.melds}).rows[0].waits.some(w=>own.includes(w.tile))) return 0;
    }
    return score(tile, tsumo)?.defen || 0;
  } catch (_) {return 0;}
};

// A missing wind never becomes a default value in a live decision. Check
// each possible assignment, including combinations with two unknown winds.
function windCases(state) {
  const winds = ['E','S','W','N'];
  const alternatives = v => winds.includes(v) ? [v] : winds;
  return alternatives(state.round).flatMap(round =>
    alternatives(state.seat).map(seat => ({round,seat})));
}
module.exports = {winNow, scoreWaits, windCases};
