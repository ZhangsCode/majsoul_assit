"""Read a v1 state into the shared, pixel-free contracts."""

from .contracts import Board, Discard, Issue, Opening, RoundEvent, RoundLog


def board_from_state(s):
    history = s.get("history")
    log = None
    if history:
        start = history.get("opening")
        log = RoundLog(
            tuple(
                RoundEvent(
                    e["step"],
                    e["kind"],
                    e["seat"],
                    e["tiles"],
                    e.get("source"),
                    e.get("taken"),
                    e.get("riichi", False),
                    e.get("tsumogiri"),
                    e.get("doraAfterDraw"),
                )
                for e in history["events"]
            ),
            history["ordered"],
            (
                Opening(start["hand"], tuple(start["points"]), start["riichiSticks"])
                if start
                else None
            ),
        )
    return Board(
        hand=s["hand"],
        melds=tuple(s["melds"]),
        concealed_kan=tuple(s["concealedKan"]),
        round=s["round"],
        seat=s["seat"],
        rivers=tuple(s["rivers"]),
        calls=tuple(s["calls"]),
        riichi=tuple(s["riichi"]),
        dora=s["dora"],
        actions=tuple(s["actions"]),
        last=Discard(**s["last"]) if s["last"] else None,
        warnings=tuple(
            Issue(w["kind"], w.get("seat"), tuple(w.get("indices", ()))) for w in s["warnings"]
        ),
        hand_number=s.get("handNumber"),
        remaining=s.get("remaining"),
        points=tuple(s["points"]) if s.get("points") else None,
        riichi_sticks=s.get("riichiSticks"),
        honba=s.get("honba"),
        east_only=s.get("eastOnly"),
        call_groups=tuple(tuple(g) for g in s.get("callGroups", ())),
        riichi_at=tuple(s.get("riichiAt", ())),
        history=log,
        opponent_ankan=tuple((seat, group) for seat, group in s.get("opponentAnkan", ())),
    )
