"""build_event: which battles count as club event attacks. Run: python3 scripts/test_event.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bs import auto_maps, build_event, count_event, event_from_app, needs_count

S, DAY = 1797926400000, 86_400_000   # S: 2026-12-22 08:00 UTC
ROW = {"id": "x", "start": S, "end": S + 3 * DAY, "tickets": 3, "maps": [15000008], "updated": S, "counted": None, "v": S}
EV = event_from_app(ROW)

A = {"type": "ranked", "mapId": 15000008, "map": "Crystal Arcade", "result": "victory"}
data = {"AAA": {
    "20261222T100000.000Z": A,
    "20261222T100300.000Z": {**A, "result": "defeat"},
    "20261222T100600.000Z": {**A, "result": "draw"},
    "20261222T101000.000Z": {**A, "mapId": 15000440},          # the other trophy-less 3v3 pool
    "20261222T101500.000Z": {**A, "trophyChange": 8},           # a trophy game
    "20261222T102000.000Z": {**A, "type": "soloRanked"},        # in-game Ranked
    "20261212T030000.000Z": A,                                  # same map, before the event
}, "BBB": {"20261221T110000.000Z": A, "20261222T110000.000Z": {**A, "mapId": 1, "trophyChange": 0}}}
ev = build_event(EV, data, ["AAA", "BBB", "CCC"])
by = ev["by"]
assert "DDD" not in by
assert [a["r"] for a in by["AAA"]["attacks"]] == ["w", "l", "d"], by["AAA"]
assert by["AAA"]["other"] == 3, by["AAA"]
assert by["BBB"] == {"attacks": [], "other": 1}, by["BBB"]
assert "CCC" not in by, "no saved games: unknown, not zero"
assert "NEW" not in build_event(EV, {"NEW": {"20261222T110000.000Z": A}}, ["NEW"])["by"], "saved games start after the event did: unknown"

# tickets: 3 at the start, 3 more every 24 hours, unused ones carry over
def counted(*times):
    return [a["c"] for a in build_event(EV, {"X": {"20261201T000000.000Z": {}, **{t + ".000Z": A for t in times}}}, ["X"])["by"]["X"]["attacks"]]
day1 = [f"20261222T10000{i}" for i in range(5)]
assert counted(*day1) == [True] * 3 + [False] * 2
assert counted(*day1, "20261223T075959", "20261223T080000") == [True] * 3 + [False] * 3 + [True], "refill at exactly 24 h"
assert counted("20261222T100000", *[f"20261223T09000{i}" for i in range(6)]) == [True] * 6 + [False], "unused carry over"
assert counted(*[f"20261225T07590{i}" for i in range(9)], "20261225T075959") == [True] * 9 + [False], "nine in all"
assert counted("20261225T080000") == [], "nothing after the end"
# given once (Mega Pig: 6 at the start) against every day (Mega Tree: 3 a day), same 12 games over 3 days
games = [f"202612{d}T1{i}0000" for d in (22, 23, 24) for i in range(4)]
def total(**k):
    e = event_from_app({**ROW, **k})
    return sum(a["c"] for a in build_event(e, {"X": {"20261201T000000.000Z": {}, **{t + ".000Z": A for t in games}}}, ["X"])["by"]["X"]["attacks"])
print("12 games in a 3-day event: 6 tickets once ->", total(tickets=6, refill="once"), "count; 3 a day ->", total(tickets=3, refill="daily"), "count")
assert total(tickets=6, refill="once") == 6 and total(tickets=3, refill="daily") == 9 and total(tickets=3) == 9

# which events get counted: running, just ended, never finished, or edited; a finished one stays frozen
E = lambda **k: {**ROW, **k}
assert not needs_count(ROW, S - 1)
assert needs_count(E(counted=S + 5), S + 10)
assert needs_count(E(counted=S + 3 * DAY + 5), S + 3 * DAY + 3_600_000)
assert not needs_count(E(counted=S + 3 * DAY + 5), S + 4 * DAY)
assert needs_count(E(counted=S + 3 * DAY - 5), S + 9 * DAY), "missed the end: count once more"
assert needs_count(E(counted=S + 4 * DAY, updated=S + 5 * DAY), S + 6 * DAY)
assert needs_count(E(counted=S + 6 * DAY, updated=S + 5 * DAY), S + 6 * DAY), "changed while it was being counted"

# a finished event keeps the club as it was at the end; a running one uses today's members that could be read
H = {t: {"20261201T000000.000Z": {}, "20261222T100000.000Z": A} for t in ("STAY", "GONE", "LATE")}
r = count_event(E(roster=["STAY", "GONE"]), H, ["STAY", "LATE"], [], S + 9 * DAY)
assert sorted(r["by"]) == ["GONE", "STAY"] and r["roster"] == ["STAY", "GONE"] and r["v"] == S, r
r = count_event(E(roster=["STAY", "GONE"]), H, ["STAY", "LATE"], ["LATE"], S + DAY)
assert sorted(r["by"]) == ["STAY"] and r["roster"] == ["STAY", "LATE"], r
assert count_event(E(roster=["STAY"]), {}, ["STAY"], [], S + 400 * DAY) is None, "pruned history never wipes a stored result"

# map suggestions: event maps have no such games the week before; Showdown and trophy games are never offered
G = {**A, "team": [1, 2], "opp": [3, 4, 5]}
maps = build_event(EV, {"X": {
    "20261222T100000.000Z": G, "20261222T100500.000Z": {**G, "mapId": 7},
    "20261220T100000.000Z": {**G, "mapId": 7}, "20261201T100000.000Z": G,
    "20261222T101000.000Z": {**G, "mapId": 8, "trophyChange": 5}, "20261222T101500.000Z": {"type": "ranked", "mapId": 9, "rank": 1},
}}, ["X"])["maps"]
assert [(m["id"], m["before"], m["games"], m["players"]) for m in maps] == [(15000008, 0, 1, 1), (7, 1, 1, 1)], maps

# automatic maps: known ones at once, new ones from 3 members, anything played the week before never (unless known)
M = lambda i, before, players, games=9: {"id": i, "before": before, "players": players, "games": games}
assert auto_maps([M(1, 0, 3), M(2, 0, 2), M(3, 5, 9), M(4, 5, 1), M(5, 1, 4)], [4]) == [1, 4, 5], "5: one stray game before the start"
trio = {t: {"20261201T000000.000Z": {}, "20261222T100000.000Z": {**G, "mapId": 50}} for t in ("P", "Q", "R")}
r = count_event(E(auto=True, maps=[], known=[]), trio, ["P", "Q", "R"], [], S + DAY)
assert r["picked"] == [50] and all(len(v["attacks"]) == 1 for v in r["by"].values()), r
r = count_event(E(auto=True, maps=[], known=[]), {"P": trio["P"]}, ["P"], [], S + DAY)
assert r["picked"] == [] and r["by"]["P"] == {"attacks": [], "other": 1, "unsure": 1}, r
r = count_event(E(auto=True, maps=[], known=[99], roster=["P"], picked=[50]), {"P": trio["P"]}, ["P"], [], S + 9 * DAY)
assert r["picked"] == [50] and len(r["by"]["P"]["attacks"]) == 1, "a finished event keeps its maps"
print("ok")
