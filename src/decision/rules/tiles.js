/* Four-player riichi. Structural calculations only; no yaku, EV or win-rate prediction. */
'use strict';
const SUITS = 'mpsz';
const HONORS = '东南西北白发中';
const TERMS = Object.freeze([0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33]);
const seats = ['自家', '下家', '对家', '上家'];
function check(pass, msg) {
  if (!pass) throw new Error(msg);
}
function base(t) {
  if (!Number.isInteger(t) || t < 0 || t > 36) throw new Error('牌编号应为 0 到 36 的整数');
  return t < 34 ? t : 4 + 9 * (t - 34);
}
function code(t) {
  const b = base(t);
  return (t < 34 ? String(1 + b % 9) : '0') + SUITS[Math.floor(b / 9)];
}
function name(t) {
  const b = base(t);
  return b >= 27 ? HONORS[b - 27] : (t >= 34 ? '赤' : '') + '一二三四五六七八九'[b % 9] + '万筒索'[Math.floor(b / 9)];
}
function parse(s = '') {
  check(typeof s === 'string', '请使用紧凑记谱，如 123m456p789s11z');
  s = s.toLowerCase().replace(/[\s,，、]+/g, '');
  check(/^(?:[0-9]+[mps]|[1-7]+z)*$/.test(s), '记谱有误，请按数字和花色分组。万筒索用 m p s，字牌用 1–7z，赤五用 0');
  const out = [];
  for (const group of s.match(/\d+[mpsz]/g) || []) {
    const suit = SUITS.indexOf(group[group.length - 1]);
    for (const digit of group.slice(0, -1)) out.push(digit === '0' ? 34 + suit : 9 * suit + Number(digit) - 1);
  }
  return out;
}
function pack(tiles) {
  let s = '', suffix = '';
  for (const t of tiles) {
    const [digit, suit] = code(t);
    if (suffix !== suit) s += suffix;
    s += digit;
    suffix = suit;
  }
  return s + suffix;
}
function counts(tiles) {
  const c = new Uint8Array(34);
  for (const t of tiles) {
    const i = base(t);
    if (++c[i] > 4) throw new Error(name(i) + '合计超过 4 张，请核对手牌、牌河、指示牌和副露，已被鸣走的牌只计一次');
  }
  return c;
}
function nextDora(tile) {
  const t = base(tile);
  if (t < 27) return t % 9 === 8 ? t - 8 : t + 1;
  if (t < 31) return t === 30 ? 27 : t + 1;
  return t === 33 ? 31 : t + 1;
}

// Minimum number of missing tiles for every (melds, pair) target in one suit.
// Two carries track the demand from sequences begun one and two ranks earlier.
// Never use a fifth copy, including copies fixed in our own melds.
const INF = 90;
function suitCosts(c, locked, offset, maxMelds) {
  const honors = offset === 27, len = honors ? 7 : 9;
  const memo = new Uint8Array(len * 250);
  function visit(i, here, next, m, p) {
    if (i === len) return m || p || here || next ? INF : 0;
    const key = ((((i * 5 + here) * 5 + next) * 5 + m) * 2 + p);
    if (memo[key]) return memo[key] - 1;
    const room = 4 - locked[offset + i] - here;
    if (room < 0) return INF;
    const owned = c[offset + i];
    let best = INF;
    const runLimit = honors || i >= len - 2 ? 0 : Math.min(room, m, 4 - next);
    for (let starts = 0; starts <= runLimit; ++starts) {
      for (let addPair = 0; addPair <= p && starts + addPair * 2 <= room; ++addPair) {
        const used = starts + addPair * 2;
        const tripLimit = m > starts && used + 3 <= room ? 1 : 0;
        for (let trip = 0; trip <= tripLimit; ++trip) {
          const missing = Math.max(0, here + used + trip * 3 - owned);
          if (missing >= best) continue;
          const tail = visit(i + 1, next + starts, starts, m - starts - trip, p - addPair);
          best = Math.min(best, missing + tail);
        }
      }
    }
    memo[key] = best + 1;
    return best;
  }
  const out = new Uint8Array((maxMelds + 1) * 2);
  for (let k = 0; k < out.length; ++k) out[k] = visit(0, 0, 0, k >> 1, k & 1);
  return out;
}
function solver(open, locked = new Uint8Array(34), allowKokushi = true) {
  const target = 4 - open, size = 2 * (target + 1);
  const tables = [new Map(), new Map(), new Map(), new Map()];
  return function solve(c) {
    let combined;
    for (let suit = 0; suit < 4; ++suit) {
      const offset = suit * 9;
      let key = 0;
      for (let t = offset; t < Math.min(offset + 9, 34); ++t) key = key * 5 + c[t];
      let part = tables[suit].get(key);
      if (!part) {
        part = suitCosts(c, locked, offset, target);
        tables[suit].set(key, part);
      }
      if (!combined) {
        combined = part;
        continue;
      }
      const result = new Uint8Array(size).fill(INF);
      for (let i = 0; i < size; ++i) {
        for (let j = 0; j < size - i; j += (i & 1) ? 2 : 1) {
          result[i + j] = Math.min(result[i + j], combined[i] + part[j]);
        }
      }
      combined = result;
    }
    const normal = combined[size - 1] - 1;
    if (open || normal === -1) return normal;
    let different = 0, pairs = 0, terms = 0, termPair = 0;
    for (const n of c) {
      if (n > 0) different++;
      if (n > 1) pairs++;
    }
    for (const t of TERMS) {
      if (c[t] > 0) terms++;
      if (c[t] > 1) termPair = 1;
    }
    return Math.min(normal, 6 - pairs + Math.max(0, 7 - different),
                    allowKokushi ? 13 - terms - termPair : INF);
  };
}
function shanten(tiles, open = 0) {
  if (typeof tiles === 'string') tiles = parse(tiles);
  check(Number.isInteger(open) && open >= 0 && open <= 4, '副露组数需为 0 到 4');
  check(tiles.length + open * 3 <= 14, '手牌与副露合计超过 14 张');
  return solver(open)(counts(tiles));
}

// Opponents' melds may arrive in arbitrary orientation and order.
function validMelds(tiles, limit) {
  if (!tiles.length) return true;
  if (!limit || tiles.length < 3 || tiles.length > limit * 4) return false;
  const c = counts(tiles);
  function tryGroups(n, left) {
    if (!n) return true;
    if (!left || n < 3 || n > 4 * left) return false;
    const t = c.findIndex(x => x > 0);
    if (t < 27 && t % 9 <= 6 && c[t + 1] && c[t + 2]) {
      --c[t]; --c[t + 1]; --c[t + 2];
      if (tryGroups(n - 3, left - 1)) return true;
      ++c[t]; ++c[t + 1]; ++c[t + 2];
    }
    for (let k = 3; k <= c[t]; k++) {
      c[t] -= k;
      if (tryGroups(n - k, left - 1)) return true;
      c[t] += k;
    }
    return false;
  }
  return tryGroups(tiles.length, limit);
}
// A coarse comparison of discard safety against one player, never a probability.
function risk(tile, river, seen, declared) {
  const t = base(tile), r = t % 9 + 1;
  if (river.has(t)) return {level: 0, reason: '现物，对方自己打过这张牌，受振听限制不能荣和它'};
  if (t >= 27) {
    if (seen[t] === 4) return {level: 1, reason: '字牌四张可见，排除双碰和单骑，仍须留意国士无双'};
    if (seen[t] === 3) return {level: 1, reason: '字牌已见三张，排除双碰，仍须留意单骑或国士无双'};
    return {level: 2, reason: '字牌已见 ' + seen[t] + ' 张，不能组成顺子，但仍可能是双碰或单骑'};
  }
  const suji = [], walls = [], oneChance = [];
  let possible = 0, blocked = 0;
  for (const dir of [-1, 1]) {
    if (r + 3 * dir < 1 || r + 3 * dir > 9) continue;
    possible++;
    const other = t + 3 * dir;
    const a = t + dir, b = t + 2 * dir;
    if (river.has(other)) {
      suji.push(name(other));
      blocked++;
    } else if (seen[a] === 4 || seen[b] === 4) {
      walls.push(name(seen[a] === 4 ? a : b));
      blocked++;
    } else if (seen[a] === 3 || seen[b] === 3) {
      oneChance.push(name(seen[a] === 3 ? a : b));
    }
  }
  const notes = [];
  if (suji.length) notes.push(suji.join('、') + '在对方牌河，形成筋');
  if (walls.length) notes.push(walls.join('、') + '四张可见，形成壁');
  if (oneChance.length) notes.push(oneChance.join('、') + '已见三张');
  if (blocked === possible) {
    notes.push('排除两面听，仍可能有其他听法');
    return {level: 1, reason: notes.join('，')};
  }
  if (blocked) notes.push('另一侧两面听仍可能成立');
  else if (oneChance.length) notes.push('搭子受限，仍可能两面听');
  else notes.push((declared ? '对方已立直，' : '') + '无现物、筋或壁保护，两面听仍可能成立');
  return {level: blocked || oneChance.length || r === 1 || r === 9 ? 2 : 3, reason: notes.join('，')};
}
// A called discard is already counted in the meld. Use the journal only
// for self-discard furiten, never for visible copy counts or click targets.
function ownDiscards(state, river) {
  const faces = new Set(river.map(base));
  if (Array.isArray(state.history?.events)) {
    for (const e of state.history.events) {
      if (e.kind === 'discard' && e.seat === 0) {
        const tiles = parse(e.tiles);
        if (tiles.length === 1) faces.add(base(tiles[0]));
      }
    }
  }
  return faces;
}
function analyze(state, {allowKokushi = true} = {}) {
  check(state && typeof state === 'object', '请先录入牌局');
  function read(s, label) {
    try {return parse(s ?? '');}
    catch (err) {throw new Error(label + '的' + err.message);}
  }
  const hand = read(state.hand, '手牌');
  const groups = state.melds ?? [];
  check(Array.isArray(groups) && groups.length <= 4, '自家副露最多四组，请分组填写');
  const melds = groups.map((g, i) => {
    const tiles = read(g, '第 ' + (i + 1) + ' 组副露');
    check(tiles.length && validMelds(tiles, 1), '第 ' + (i + 1) + ' 组副露应是顺子、刻子或杠');
    return tiles;
  });
  const inPlay = hand.length + 3 * melds.length;
  check(inPlay === 13 || inPlay === 14, '当前暗牌 ' + hand.length + ' 张，副露 ' + melds.length + ' 组。每组按 3 张计算，合计应为 13 或 14 张');
  const indicators = read(state.dora, '宝牌指示牌');
  check(indicators.length <= 5, '宝牌指示牌不能超过 5 张');
  for (const key of ['rivers', 'calls', 'riichi']) check(state[key] == null || Array.isArray(state[key]) && state[key].length <= 4, '牌河、副露和立直信息应按自家、下家、对家、上家填写');
  const rivers = seats.map((label, i) => read(state.rivers?.[i], label + '牌河'));
  const calls = seats.map((label, i) => {
    if (!i) return melds.flat();
    const tiles = read(state.calls?.[i], label + '副露');
    check(validMelds(tiles, 4), label + '副露无法组成合法的顺子、刻子或杠，请核对牌面');
    return tiles;
  });
  const visible = hand.concat(calls.flat(), rivers.flat(), indicators);
  const seen = counts(visible);
  for (let red = 34; red <= 36; ++red) check(visible.filter(t => t === red).length <= 1, name(red) + '超过一张，请核对红色五与普通五');
  const discardSets = rivers.map(r => new Set(r.map(base)));
  discardSets[0] = ownDiscards(state, rivers[0]);
  const dora = indicators.map(nextDora);
  const doraValue = t => dora.filter(dt => dt === base(t)).length + Number(t >= 34);
  const doraCount = hand.concat(calls[0]).reduce((sum, t) => sum + doraValue(t), 0);
  const locked = counts(calls[0]);
  const solve = solver(melds.length, locked, allowKokushi);
  const c = counts(hand), current = solve(c);
  const candidates = inPlay === 14 ? [...new Set(hand)] : [null];
  const rows = candidates.map(tile => {
    const removed = tile == null ? null : base(tile);
    if (removed != null) c[removed]--;
    const after = solve(c);
    const uke = [], waits = [];
    let total = 0, furiten = false;
    for (let t = 0; t < 34; ++t) {
      const n = 4 - seen[t];
      if (c[t] + locked[t] >= 4 || (!n && after !== 0)) continue;
      c[t]++;
      const improves = solve(c) < after;
      c[t]--;
      if (!improves) continue;
      if (!after) {
        waits.push({tile: t, n});
        if (t === removed || discardSets[0].has(t)) furiten = true;
      }
      if (n) {
        uke.push({tile: t, n});
        total += n;
      }
    }
    if (removed != null) c[removed]++;
    const risks = tile == null ? [] : [1, 2, 3].map(i => risk(tile, discardSets[i], seen, state.riichi?.[i]));
    return {tile, shanten: after, total, uke, waits, furiten, risks, doraLoss: tile == null ? 0 : doraValue(tile)};
  });
  rows.sort((a, b) => a.shanten - b.shanten || b.total - a.total || Number(a.furiten) - Number(b.furiten) || a.doraLoss - b.doraLoss || base(a.tile) - base(b.tile));
  return {shanten: current, rows, dora, doraCount};
}
module.exports = Object.freeze({parse, code, base, name, pack, counts, nextDora, shanten, analyze, ownDiscards, TERMS});
