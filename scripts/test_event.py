"""build_event: which battles count as club event attacks. Run: python3 scripts/test_event.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bs import build_event

A = {"type": "ranked", "mapId": 15000008, "map": "Crystal Arcade", "result": "victory"}
data = {"AAA": {
    "20261222T100000.000Z": A,
    "20261222T100300.000Z": {**A, "result": "defeat"},
    "20261222T100600.000Z": {**A, "result": "draw"},
    "20261222T101000.000Z": {**A, "mapId": 15000440},          # the other trophy-less 3v3 pool
    "20261222T101500.000Z": {**A, "trophyChange": 8},           # a trophy game
    "20261222T102000.000Z": {**A, "type": "soloRanked"},        # in-game Ranked
    "20261212T030000.000Z": A,                                  # same map, before the event
}, "BBB": {"20261222T110000.000Z": {**A, "mapId": 1, "trophyChange": 0}}}
ev = build_event(data, ["AAA", "BBB", "CCC"])
by = ev["by"]
assert ev["tickets"] == 3 and "DDD" not in by
assert [a["r"] for a in by["AAA"]["attacks"]] == ["w", "l", "d"], by["AAA"]
assert by["AAA"]["other"] == 3, by["AAA"]
assert by["BBB"] == {"attacks": [], "other": 1}, by["BBB"]
assert by["CCC"] == {"attacks": [], "other": 0}, by["CCC"]
print("ok")
