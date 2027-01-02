"""Read a local diagnostic session. Never capture, click or invoke a cloud engine."""

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from core.contracts import SEATS, unpack
from core.wire import board_from_state
from desktop.debug import HOME, ORIGINS, OWN_FILE
from desktop.incidents import NAME as CLIP_NAME

LOCAL = ("rules", "kobalab", "jianyang", "mortal")


def engines(rows):
    return list(dict.fromkeys(r["engine"] for r in rows if r.get("engine")))


def regions(frame):
    """List each observed problem area just once per linked decision."""
    names = {
        "river": "牌河",
        "meld": "副露",
        "hand": "手牌",
        "dora": "宝牌指示牌",
        "count": "可见张数",
        "redKan": "红五杠",
    }
    out = []
    for issue in (frame.get("state") or {}).get("warnings", ()):
        seat, kind = issue.get("seat"), issue["kind"]
        prefix = SEATS[seat] if type(seat) is int and 0 <= seat < 4 else ""
        out.append(prefix + names.get(kind, kind))
    return list(dict.fromkeys(out))


def load(home=HOME, run=None):
    paths = sorted(
        p
        for p in home.glob("run-*.jsonl")
        if OWN_FILE.fullmatch(p.name) and p.is_file() and not p.is_symlink()
    )
    if not paths:
        raise ValueError("还没有 Debug 记录，请在面板勾选 Debug 本地记录。")
    names = sorted({p.stem.rsplit("-", 1)[0] for p in paths})
    prefix = run or names[-1]
    if prefix not in names:
        raise ValueError("找不到这次启动记录。")
    rows = []
    for path in paths:
        if not path.stem.startswith(prefix + "-"):
            continue
        with path.open("rb") as f:
            for line in f:
                if not line.endswith(b"\n"):
                    continue  # writer still appending the last record
                row = json.loads(line)
                rows.append(row)
    return prefix, rows


def report(rows, engine="mortal"):
    total, reasons, issues, hands = Counter(), Counter(), Counter(), {}
    identity = key = None
    hand_id = 0
    for row in rows:
        kind = row["kind"]
        b, r = row.get("state"), row.get("reply", {})
        if kind == "start":
            identity = key = None
        if row.get("engine") and row["engine"] != engine:
            continue
        if (
            b
            and b.get("round")
            and b.get("seat")
            and b.get("handNumber")
            and b.get("honba") is not None
        ):
            new = (b["round"], b["handNumber"], b["seat"], b["honba"])
            if new != identity:
                identity = new
                hand_id += 1
                wind = "东南西北"["ESWN".index(new[0])]
                key = f"{hand_id:02}  {wind}{new[1]}局 {new[3]}本场"
            if b.get("history", {}) and b["history"].get("opening"):
                hands.setdefault(key, Counter())["opening"] = 1
        if kind in ("unread", "unclear", "fallback", "history", "stalled"):
            total[kind] += 1
            issues[(kind, row["reason"])] += 1
        if kind in ("chain", "retry"):
            total[kind] += 1
        if kind != "click" or row.get("engine") != engine:
            continue
        name = engine if engine in ORIGINS and r.get("strategy") == ORIGINS[engine] else "other"
        total[name] += 1
        if name == "mortal" and "切法分歧" in r.get("strategyNote", ""):
            total["robust"] += 1
        if name == "mortal" and "抽样" in r.get("strategyNote", ""):
            total["sampled"] += 1
        hands.setdefault(key or "未知局", Counter())[name] += 1
        if name != engine:
            prefix = "中途丢失起手 · " if row.get("lost_opening") else ""
            reasons[prefix + (r.get("strategyNote") or r.get("strategy") or "来源不明")] += 1
    return total, reasons, issues, hands


def rate(c, engine="mortal"):
    n = c[engine] + c["other"]
    if engine not in ORIGINS:
        return f"提交 {n}（自定义引擎未标定策略名）"
    return f"{c[engine]}/{n} ({c[engine]/n:.1%})" if n else "暂无自动提交"


def response_windows(rows, engine="mortal"):
    """Group observations, never infer unobserved menus or game acceptance."""
    pending = []
    priority = {
        r["frame"]
        for r in rows
        if r["kind"] == "priority" and r.get("engine") == engine and r.get("frame") is not None
    }
    submissions = {
        r.get("frame")
        for r in rows
        if r["kind"] == "click" and r.get("engine", engine) == engine
    }

    def finish(ended):
        status = "closed" if ended else "open"
        if any(r["id"] in submissions for r in pending):
            status = "submitted"
        elif ended and any(r["id"] in priority for r in pending):
            status = "priority"
        return status, pending[0], pending[-1]

    for row in rows:
        if row["kind"] in ("click", "chain"):
            continue
        if (
            row["kind"] in ("start", "stop")
            or "automatic" in row
            and (not row["automatic"] or row.get("engine") != engine)
        ):
            if pending:
                yield finish(False)
                pending = []
            continue
        if not row.get("automatic") or row.get("continuation"):
            continue
        state = row.get("state") or {}
        # Single-button frames count too. "过" by itself is ambiguous.
        if set(row.get("verified", ())) & {"吃", "碰", "杠", "荣和", "自摸", "立直", "流局"}:
            if pending:
                prev = pending[-1].get("state") or {}
                if any(
                    prev.get(k) is not None and state.get(k) is not None and prev[k] != state[k]
                    for k in ("round", "handNumber", "honba", "remaining")
                ):
                    yield finish(True)
                    pending = []
            pending.append(row)
        elif pending and state and not state.get("actions") and row["kind"] != "unread":
            yield finish(True)
            pending = []
    if pending:
        yield finish(False)


def discard_readbacks(rows, engine=None):
    """Compare each submitted discard with the next clear river or journal.

    The elapsed time includes capture and analysis delays. The game can
    auto-discard the same tile on timeout, so a match does not prove a click.
    """
    frames = {r["id"]: r for r in rows}
    fields = ("round", "seat", "handNumber", "honba")
    for index, receipt in enumerate(rows):
        if engine is not None and receipt.get("engine") != engine:
            continue
        if receipt["kind"] not in ("click", "chain") or receipt.get("label") != "舍牌":
            continue
        target = receipt.get("reply", {}).get("tile")
        old = frames.get(receipt.get("frame"), {}).get("state") or {}
        proof = seen = delay = None
        if target and old.get("rivers") and all(old.get(k) is not None for k in fields):
            river = unpack(old["rivers"][0])
            previous = (old.get("history") or {}).get("events", [])
            for j in range(index + 1, len(rows)):
                row = rows[j]
                if row["kind"] in ("click", "chain", "start", "stop") or (
                    row.get("automatic") is False
                    or row.get("engine", receipt.get("engine")) != receipt.get("engine")
                ):
                    break
                b = row.get("state") or {}
                if (
                    row["kind"] not in ("frame", "history", "fallback")
                    or not b.get("rivers")
                    or b.get("warnings")
                    or not (row.get("reply", {}).get("ok") or (b.get("riichi") or [False])[0])
                    or any(b.get(k) is None for k in fields)
                ):
                    continue
                if any(b[k] != old[k] for k in fields):
                    break
                current = unpack(b["rivers"][0])
                log = b.get("history") or {}
                events = log.get("events", [])
                n = len(previous)
                if len(current) > len(river) and current[: len(river)] == river:
                    seen = current[len(river)]
                elif (
                    n
                    and log.get("ordered")
                    and len(events) > n
                    and events[:n] == previous
                    and events[n].get("kind") == "discard"
                    and events[n].get("seat") == 0
                ):
                    seen = events[n].get("tiles")
                if seen:
                    proof = row["id"]
                    if row.get("time") and receipt.get("time"):
                        delay = (
                            datetime.fromisoformat(row["time"])
                            - datetime.fromisoformat(receipt["time"])
                        ).total_seconds()
                    break
        yield receipt["id"], target, seen, proof, delay


def image_status(row, home, key="image"):
    name = row.get(key, "")
    if not OWN_FILE.fullmatch(name) or not name.endswith(".png"):
        return "无留图"
    path = home / name
    return name if path.is_file() and not path.is_symlink() else "图片已轮换或移走"


TIMELINE = ("incident", "gap", "page", "mode", "rejected")


def show_incidents(rows, home=HOME):
    clips = [r for r in rows if r["kind"] in TIMELINE]
    followups = {r["incident"]: r["reason"] for r in rows if r["kind"] == "priority"}
    if not clips:
        return
    print("\n异常回放、弹窗与结算（编号与 JSONL 一致，时间为本机时间）")
    pages = Counter(r["label"] for r in clips if r["kind"] == "page")
    if pages:
        print("页面点击", "、".join(f"{name} {n} 次" for name, n in pages.items()))
    for row in clips:
        label = f"  #{row['id']} {row['time'][11:19]}"
        if row["kind"] == "rejected":
            print(label, "取消 ·", row["reason"])
            if row.get("comparison"):
                print("    左为分析帧，右为复核帧", image_status(row, home, "comparison"))
            continue
        if row["kind"] == "mode":
            print(label, "自动打牌已开启" if row["automatic"] else "仅提示，自动打牌已关闭")
            continue
        if row["kind"] == "page":
            continue
        print(f"{label} {row['reason']} · {row['duration']:.1f} 秒")
        if row["id"] in followups:
            print("    未见点击，" + followups[row["id"]])
        if row["kind"] == "gap":
            print("    无可用前台画面，未截图")
            continue
        name = row.get("clip", "")
        if CLIP_NAME.fullmatch(name):
            path = home / "incidents" / name
            if path.is_file() and not path.is_symlink():
                print("    双击打开", path)
                continue
        print("    回放正在写入、已轮换或未保存")


def display(rows, home=HOME):
    selected = engines(rows)
    if not selected:
        print("尚无带引擎标识的牌桌记录。")
    for engine in selected:
        _display(rows, home, engine)
    show_incidents(rows, home)


def _display(rows, home, engine):
    counts, reasons, issues, hands = report(rows, engine)
    print(f"\n{ORIGINS.get(engine, engine)}  独立自动提交  " + rate(counts, engine))
    if engine == "mortal":
        print("其中使用 Mortal 多分支评分决策", counts["robust"])
        print("其中使用切法抽样的提交", counts["sampled"], "（可与评分决策重叠）")
    print("单独执行的组合、立直选牌或鸣后舍牌", counts["chain"])
    print("已复核倒计时的同位置补点", counts["retry"])
    checks = list(discard_readbacks(rows, engine))
    if checks:
        same = sum(bool(tile and tile == seen) for _, tile, seen, _, _ in checks)
        late = sum(delay is not None and delay >= 8 for *_, delay in checks)
        print(
            f"舍牌回读（含后续舍牌） {len(checks)}  相符 {same}  "
            f"未读到 {sum(not t[2] for t in checks)}  至少 8 秒后才读到 {late}"
        )
        for number, target, seen, proof, delay in checks:
            if not seen:
                print(f"  #{number} 预期 {target} · 未见清晰回读，可能仍在进行")
            elif seen != target or (delay is not None and delay >= 8):
                elapsed = f" · {delay:.1f} 秒后" if delay is not None else ""
                print(f"  #{number} 预期 {target}{elapsed} · #{proof} 读到 {seen}")
        print("回读只核对牌河或逐巡的新牌，不能排除客户端超时自动出牌。")
    for row in rows:
        if row["kind"] == "stalled" and row.get("engine") == engine:
            print(
                f"  操作待核 #{row['receipt']} · {row['duration']:.1f} 秒后牌面未变 · 复查 #{row['id']} · {image_status(row,home)}"
            )
    for name, group in hands.items():
        if group[engine] + group["other"]:
            print(" ", name, "有起手" if group["opening"] else "未见起手", rate(group, engine))
    for why, n in reasons.most_common():
        if engine in ORIGINS:
            print("  其他策略提交", n, why)
    if counts["other"] and engine in ORIGINS:
        by_id = {row["id"]: row for row in rows}
        areas = Counter()
        for row in rows:
            if (
                row["kind"] == "click"
                and row.get("engine") == engine
                and row.get("reply", {}).get("strategy") != ORIGINS[engine]
            ):
                source = by_id.get(row.get("frame"))
                info = (
                    f"帧 #{source['id']} · {image_status(source, home)}"
                    if source
                    else "原帧未保留"
                )
                parts = regions(source or {})
                areas.update(parts)
                why = row.get("reply", {}).get("strategyNote", "")
                detail = " · ".join(filter(None, (why, "、".join(parts))))
                print(f"  #{row['id']} {row['time'][11:19]} {row['label']} · {info} · {detail}")
        for area, n in areas.most_common():
            print(f"  其中涉及{area}待核 {n} 次")
    windows = list(response_windows(rows, engine))
    if windows:
        n = Counter(w[0] for w in windows)
        print(
            f"已识别的操作窗口 {len(windows)}  有提交 {n['submitted']}  他家碰杠 {n['priority']}  未见提交 {n['closed']}  记录中断或进行中 {n['open']}"
        )
        for status, first, last in windows:
            if status != "submitted":
                reason = "未见提交" if status == "closed" else "待核"
                if status == "priority":
                    reason = "未见提交，随后他家碰杠"
                print(
                    f"  {reason} #{first['id']}~#{last['id']} {'/'.join(first['verified'])} "
                    f"{last.get('reason', '')} {last.get('control', '')}"
                )
    print("以下为去重后的异常记录。等待、动画与漏读不等于已提交的决策。")
    for (kind, reason), n in issues.most_common(10):
        print(f"  {n:4}  {kind:9} {reason}")
    for row in [r for r in rows if r.get("engine") == engine][-100:]:
        if row["kind"] in ("unread", "unclear", "fallback", "history") and row.get("image"):
            print(
                f"  #{row['id']} {row['time'][11:19]} {row['reason']}  {image_status(row, home)}"
            )


def reread(row, home=HOME):
    import cv2
    import numpy as np
    from recognition.reader import TableReader

    def read(key):
        name = row.get(key, "")
        if not OWN_FILE.fullmatch(name) or not name.endswith(".png"):
            return None
        path = home / name
        if not path.is_file() or path.is_symlink():
            return None
        return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)

    image = read("image")
    if image is None:
        return None
    reader = TableReader()
    try:
        before = read("before")
        if before is not None and before.shape == image.shape:
            reader.read(before, 0)
            return reader.read_clip(image, 0.35, (before,))
        return reader.read(image, 0.35)
    finally:
        reader.close()


def _forecast_context(rows, pos, after=-1):
    """JianYangAI updates opponent forecasts on waiting frames as well as clicks."""
    target = rows[pos]["state"]
    keys = ("round", "handNumber", "honba", "seat")
    prior = []
    for i in range(pos - 1, after, -1):
        row = rows[i]
        if row["kind"] in ("start", "stop") or row.get("engine") != "jianyang":
            break
        b = row.get("state")
        if not b or not row.get("reply", {}).get("ok"):
            continue
        if any(b.get(k) is not None and b.get(k) != target.get(k) for k in keys):
            break
        if b.get("remaining") is not None and target.get("remaining") is not None:
            if b["remaining"] < target["remaining"]:
                break
        prior.append(b)
    return reversed(prior)


def inspect_case(rows, index):
    from decision.engine import JsonEngine, load_config

    by_id = {r["id"]: r for r in rows}
    row = by_id.get(index)
    if row and row["kind"] in ("click", "chain"):
        row = by_id.get(row.get("frame"))
    if not row:
        raise ValueError("该记录已轮换或编号不存在。")
    if row["kind"] in TIMELINE:
        show_incidents([row])
        return
    print("记录时", row.get("reason", ""), row.get("reply", {}))
    obs = reread(row)
    if obs is None:
        print("没有保留该帧图片，可能已去重或轮换。")
    else:
        b = obs.board
        print(
            "重新识别",
            obs.status or "可读",
            (b.hand, b.rivers, b.last, b.riichi_at, b.actions, b.warnings) if b else "",
        )
    # Keep old board and new visual result separate. A screenshot cannot stand
    # in for a full journal, and the two observations may no longer agree.
    selected = row.get("engine")
    if selected not in LOCAL:
        print("仅复查画面。云端和自定义引擎不执行重算。")
    elif row.get("state"):
        board = board_from_state(row["state"])
        if board.size == 14 or board.actions:
            engine = JsonEngine(load_config(selected))
            try:
                engine.prepare()
                if selected == "jianyang":
                    for earlier in _forecast_context(rows, rows.index(row)):
                        engine.decide(board_from_state(earlier))
                print("原始牌局按本地引擎重算", ORIGINS[selected], engine.decide(board))
            finally:
                engine.close()


def compare(rows, decide, engine="mortal", reset=None):
    """Replay exact saved states, never infer missing events or change original results."""
    positions = {r["id"]: i for i, r in enumerate(rows)}
    previous = -1
    counts, issues = Counter(), []
    keys = ("action", "tile", "indices", "followTile")
    for row in rows:
        if row["kind"] != "click" or row.get("engine") != engine:
            continue
        old = row.get("reply", {})
        pos = positions.get(row.get("frame"))
        frame = rows[pos] if pos is not None else {}
        actual = old.get("strategy") == ORIGINS[engine]
        counts["total"] += 1
        counts["original"] += int(actual)
        if not frame.get("state"):
            issues.append((row["id"], "无关联牌局"))
            counts["missing"] += 1
            continue
        try:
            if engine == "jianyang":
                # Replay each retained state at most once, without reusing
                # forecasts across a worker change or a recording boundary.
                if (
                    reset
                    and previous >= 0
                    and any(
                        r["kind"] in ("start", "stop") or r.get("engine") != engine
                        for r in rows[previous + 1 : pos]
                    )
                ):
                    reset()
                for earlier in _forecast_context(rows, pos, previous):
                    decide(board_from_state(earlier))
                previous = pos
            reply = decide(board_from_state(frame["state"]))
        except (ValueError, KeyError, TimeoutError, RuntimeError, OSError) as exc:
            counts["error"] += 1
            issues.append((row["id"], "无法重算 · " + type(exc).__name__))
            continue
        if (
            not reply.get("ok")
            or reply.get("action") in (None, "等待")
            or reply.get("strategy") != ORIGINS[engine]
        ):
            counts["lost" if actual else "remaining"] += 1
            issues.append(
                (
                    row["id"],
                    reply.get("strategyNote") or reply.get("message") or "未获得模型建议",
                )
            )
            continue
        counts["replay"] += 1
        counts["sampled"] += int("抽样" in reply.get("strategyNote", ""))
        counts["robust"] += int("切法分歧" in reply.get("strategyNote", ""))
        if not actual:
            counts["recovered"] += 1
        elif any(old.get(k) != reply.get(k) for k in keys):
            counts["changed"] += 1
            issues.append((row["id"], "模型建议有变化"))
    return counts, issues


def compare_session(rows):
    print("仅重算保存的牌局状态，无法恢复旧图中的漏读，不会修改实战数据。")
    selected = engines([r for r in rows if r["kind"] == "click"])
    if not selected:
        print("暂无独立自动提交。")
    for key in selected:
        if key not in LOCAL:
            print("跳过云端或自定义引擎", key)
            continue
        try:
            _compare_engine(rows, key)
        except (OSError, ValueError, KeyError, TimeoutError, RuntimeError) as exc:
            print(ORIGINS[key], "未能启动本地重算", str(exc))


def _compare_engine(rows, key):
    from decision.engine import JsonEngine, load_config

    engine = JsonEngine(load_config(key))
    try:
        engine.prepare()
        c, issues = compare(rows, engine.decide, key, reset=engine.close)
    finally:
        engine.close()
    print(
        f"{ORIGINS[key]}  独立提交 {c['total']}  实战采用 {c['original']}  重算采用 {c['replay']}"
    )
    if key == "mortal":
        print(f"抽样 {c['sampled']}，评分决策 {c['robust']}")
    print(
        f"原回退现可用 {c['recovered']}  仍回退 {c['remaining']}  新回退 {c['lost']}  模型建议变化 {c['changed']}  无法复查 {c['missing']+c['error']}"
    )
    for i, msg in issues:
        print(f"  #{i} {msg}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", help="指定 run-年月日-时分秒微秒，默认最近一次")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--clips", action="store_true", help="列出回放、中断、自动开关、取消原因及页面点击"
    )
    mode.add_argument("--case", type=int, help="复查记录编号，按原来选择的内置本地引擎重算")
    mode.add_argument(
        "--compare", action="store_true", help="按原引擎批量重算，跳过云端及自定义引擎"
    )
    args = parser.parse_args()
    try:
        prefix, rows = load(run=args.run)
        print(prefix)
        if args.clips:
            if not any(r["kind"] in TIMELINE for r in rows):
                print("本次运行还没有异常回放或页面点击。")
            show_incidents(rows)
        elif args.case is not None:
            inspect_case(rows, args.case)
        elif args.compare:
            compare_session(rows)
        else:
            display(rows)
    except (OSError, ValueError, KeyError, TimeoutError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
