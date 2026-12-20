"""Read a local diagnostic session. Never capture, click or invoke a cloud engine."""

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from core.contracts import unpack
from core.wire import board_from_state
from desktop.debug import HOME, MORTAL, OWN_FILE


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


def report(rows):
    total, reasons, issues, hands = Counter(), Counter(), Counter(), {}
    identity = key = None
    hand_id = 0
    for row in rows:
        kind = row["kind"]
        b, r = row.get("state"), row.get("reply", {})
        if kind == "start":
            identity = key = None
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
        if kind != "click" or row.get("engine") != "mortal":
            continue
        name = "mortal" if r.get("strategy") == MORTAL else "other"
        total[name] += 1
        if name == "mortal" and "切法分歧" in r.get("strategyNote", ""):
            total["robust"] += 1
        if name == "mortal" and "抽样" in r.get("strategyNote", ""):
            total["sampled"] += 1
        hands.setdefault(key or "未知局", Counter())[name] += 1
        if name != "mortal":
            prefix = "中途丢失起手 · " if row.get("lost_opening") else ""
            reasons[prefix + (r.get("strategyNote") or r.get("strategy") or "来源不明")] += 1
    return total, reasons, issues, hands


def rate(c):
    n = c["mortal"] + c["other"]
    return f"{c['mortal']}/{n} ({c['mortal']/n:.1%})" if n else "暂无自动提交"


def response_windows(rows):
    """Group observations, never infer unobserved menus or game acceptance."""
    pending = []
    submissions = {r.get("frame") for r in rows if r["kind"] == "click"}

    def finish(ended):
        status = "closed" if ended else "open"
        if any(r["id"] in submissions for r in pending):
            status = "submitted"
        return status, pending[0], pending[-1]

    for row in rows:
        if row["kind"] in ("click", "chain"):
            continue
        if (
            row["kind"] in ("start", "stop")
            or "automatic" in row
            and (not row["automatic"] or row.get("engine") != "mortal")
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


def discard_readbacks(rows):
    """Compare each submitted discard with the next clear river or journal.

    The elapsed time includes capture and analysis delays. The game can
    auto-discard the same tile on timeout, so a match does not prove a click.
    """
    frames = {r["id"]: r for r in rows}
    fields = ("round", "seat", "handNumber", "honba")
    for index, receipt in enumerate(rows):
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


def image_status(row, home):
    name = row.get("image", "")
    if not OWN_FILE.fullmatch(name) or not name.endswith(".png"):
        return "无留图"
    path = home / name
    return name if path.is_file() and not path.is_symlink() else "图片已轮换或移走"


def display(rows, home=HOME):
    counts, reasons, issues, hands = report(rows)
    print("选择本地 Mortal 时的独立自动提交  " + rate(counts))
    print("其中使用 Mortal 多分支评分决策", counts["robust"])
    print("其中使用切法抽样的提交", counts["sampled"], "（可与评分决策重叠）")
    print("单独执行的组合、立直选牌或鸣后舍牌", counts["chain"])
    print("已复核倒计时的同位置补点", counts["retry"])
    checks = list(discard_readbacks(rows))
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
        if row["kind"] == "stalled":
            print(
                f"  操作待核 #{row['receipt']} · {row['duration']:.1f} 秒后牌面未变 · 复查 #{row['id']} · {image_status(row,home)}"
            )
    for name, group in hands.items():
        if group["mortal"] + group["other"]:
            print(" ", name, "有起手" if group["opening"] else "未见起手", rate(group))
    for why, n in reasons.most_common():
        print("  实际回退", n, why)
    if counts["other"]:
        by_id = {row["id"]: row for row in rows}
        for row in rows:
            if (
                row["kind"] == "click"
                and row.get("engine") == "mortal"
                and row.get("reply", {}).get("strategy") != MORTAL
            ):
                source = by_id.get(row.get("frame"))
                info = (
                    f"帧 #{source['id']} · {image_status(source, home)}"
                    if source
                    else "原帧未保留"
                )
                print(f"  回退 #{row['id']} {row['time'][11:19]} {row['label']} · {info}")
    windows = list(response_windows(rows))
    if windows:
        n = Counter(w[0] for w in windows)
        print(
            f"已识别的操作窗口 {len(windows)}  有提交 {n['submitted']}  未见提交 {n['closed']}  记录中断或进行中 {n['open']}"
        )
        for status, first, last in windows:
            if status != "submitted":
                reason = "未见提交" if status == "closed" else "待核"
                print(
                    f"  {reason} #{first['id']}~#{last['id']} {'/'.join(first['verified'])} {first.get('reason', '')}"
                )
    print("以下为去重后的异常记录。等待、动画与漏读不等于已提交的决策。")
    for (kind, reason), n in issues.most_common(10):
        print(f"  {n:4}  {kind:9} {reason}")
    for row in rows[-100:]:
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


def inspect_case(rows, index):
    from decision.engine import JsonEngine, load_config

    by_id = {r["id"]: r for r in rows}
    row = by_id.get(index)
    if row and row["kind"] in ("click", "chain"):
        row = by_id.get(row.get("frame"))
    if not row:
        raise ValueError("该记录已轮换或编号不存在。")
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
    if row.get("state"):
        board = board_from_state(row["state"])
        if board.size == 14 or board.actions:
            engine = JsonEngine(load_config("mortal"))
            try:
                print("原始牌局按当前本地模型重算", engine.decide(board))
            finally:
                engine.close()


def compare(rows, decide):
    """Replay exact saved states, never infer missing events or change original results."""
    by_id = {r["id"]: r for r in rows}
    counts, issues = Counter(), []
    keys = ("action", "tile", "indices", "followTile")
    for row in rows:
        if row["kind"] != "click" or row.get("engine") != "mortal":
            continue
        old = row.get("reply", {})
        frame = by_id.get(row.get("frame"), {})
        actual = old.get("strategy") == MORTAL
        counts["total"] += 1
        counts["original"] += int(actual)
        if not frame.get("state"):
            issues.append((row["id"], "无关联牌局"))
            counts["missing"] += 1
            continue
        try:
            reply = decide(board_from_state(frame["state"]))
        except (ValueError, KeyError, TimeoutError, RuntimeError, OSError) as exc:
            counts["error"] += 1
            issues.append((row["id"], "无法重算 · " + type(exc).__name__))
            continue
        if (
            not reply.get("ok")
            or reply.get("action") in (None, "等待")
            or reply.get("strategy") != MORTAL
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
    from decision.engine import JsonEngine, load_config

    engine = JsonEngine(load_config("mortal"))
    try:
        engine.prepare()
        c, issues = compare(rows, engine.decide)
    finally:
        engine.close()
    print("仅重算保存的牌局状态，无法恢复旧图中的漏读，不会修改实战数据。")
    print(
        f"独立提交 {c['total']}  实战 Mortal {c['original']}  重算 Mortal {c['replay']}（抽样 {c['sampled']}，评分决策 {c['robust']}）"
    )
    print(
        f"原回退现可用 {c['recovered']}  仍回退 {c['remaining']}  新回退 {c['lost']}  模型建议变化 {c['changed']}  无法复查 {c['missing']+c['error']}"
    )
    for i, msg in issues:
        print(f"  #{i} {msg}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", help="指定 run-年月日-时分秒微秒，默认最近一次")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--case", type=int, help="复查记录编号，按保存的牌局调用本地 Mortal")
    mode.add_argument(
        "--compare", action="store_true", help="批量重算本次运行的本地 Mortal 提交与回退"
    )
    args = parser.parse_args()
    try:
        prefix, rows = load(run=args.run)
        print(prefix)
        if args.case is not None:
            inspect_case(rows, args.case)
        elif args.compare:
            compare_session(rows)
        else:
            display(rows)
    except (OSError, ValueError, KeyError, TimeoutError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
