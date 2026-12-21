"""Tests for ranked_matches and the records built from it. Run: python3 scripts/test_matches.py (exit 1 on failure)."""
import sys, time
from datetime import datetime, timezone, timedelta
sys.path.insert(0, __file__.rsplit("/", 1)[0])
import bs

fails = 0
def ok(c, m):
    global fails
    print(("ok   " if c else "FAIL ") + m)
    fails += 0 if c else 1

base = datetime.now(timezone.utc) - timedelta(days=2)
T = lambda mins: (base + timedelta(minutes=mins)).strftime("%Y%m%dT%H%M%S.000Z")
def g(b=7, res="victory", ban=9, team=(1, 2), opp=(3, 4, 5), **o):
    r = {"type": "soloRanked", "mode": "gemGrab", "mapId": 1, "brawler": b, "result": res, "ban": ban, "team": list(team), "opp": list(opp)}
    r.update(o)
    return {k: v for k, v in r.items() if v is not None}

# a 2-1 is one match, one pick, one win
s = bs.build_stats({T(0): g(), T(3): g(res="defeat"), T(6): g()})["overall"]
ok(s["picks"] == [[7, 1, 0]] and s["bans"] == [[9, 1]], f"a 2-1 counts once: {s['picks']} {s['bans']}")
# two matches back to back on one map, different drafts (the Diamond case the review found)
s = bs.build_stats({T(0): g(res="defeat", ban=9), T(3): g(b=8, ban=5, team=(6, 2), opp=(7, 4, 5))})["overall"]
ok(s["l"] == 1 and s["w"] == 1, f"a different draft is a new match: {s['w']}-{s['l']}")
# a draw is left out, as the app's log leaves it out
s = bs.build_stats({T(0): g(res="draw", ban=4), T(3): g(res="defeat", ban=11, opp=(1, 111, 50))})["overall"]
ok(s["bans"] == [[11, 1]] and (s["w"], s["l"]) == (0, 1), f"draws are not counted: {s['bans']} {s['w']}-{s['l']}")
# other members' games in between stay out of the match
s = bs.build_stats({T(0) + "|A": g(), T(1) + "|B": g(b=8, ban=5, res="defeat"), T(3) + "|A": g(res="defeat"), T(6) + "|A": g()})["overall"]
ok(sorted(s["picks"]) == [[7, 1, 0], [8, 0, 1]], f"each member grouped on their own: {s['picks']}")
# game 1 without the brawler: the match still counts, from game 2
s = bs.build_stats({T(0): g(b=None), T(3): g()})["overall"]
ok(s["picks"] == [[7, 1, 0]], f"a gap in game 1 doesn't drop the match: {s['picks']}")
# two members in one match, one log missing game 1: still one entry, with both tags and the full result
gm = bs.build_games({"A": {T(0): g(), T(3): g()}, "B": {T(3): g()}})["games"]
ok(len(gm) == 1 and sorted(gm[0]["by"]) == ["A", "B"] and gm[0]["res"] == "w", f"one match seen twice is one entry: {gm}")
# a 2-1 where one member's log has only games 2-3 (1-1 seen): the fuller copy sets the result
gm = bs.build_games({"A": {T(3): g(res="defeat"), T(6): g()}, "B": {T(0): g(res="defeat"), T(3): g(), T(6): g()}})["games"]
ok(len(gm) == 1 and gm[0]["res"] == "w", f"the fullest copy sets the result: {gm}")
# 180-day line: a match counts when its last game is inside
old = datetime.now(timezone.utc) - timedelta(days=bs.GAMES_DAYS, minutes=2)
O = lambda mins: (old + timedelta(minutes=mins)).strftime("%Y%m%dT%H%M%S.000Z")
ok(len(bs.build_games({"A": {O(0): g(), O(4): g()}})["games"]) == 1, "a match straddling the 180-day line is kept")
sys.exit(1 if fails else 0)
