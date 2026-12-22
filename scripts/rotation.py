"""Prints the game's official event rotation: every slot with its map and times. Run by hand (rotation.yml) to see
whether a club event (Mega Pig, Mega Tree) is listed while it is on. Public game data only: no player or club."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bs import Fail, KeySession

CLUB_EVENT_MAPS = {15000008, 15000924, 15000753, 15001155, 15001177}   # Mega Tree, 22-25 Dec 2026


def main():
    with KeySession("gh-rotation-") as s:
        rot = s.get("/events/rotation")
    rows = rot if isinstance(rot, list) else rot.get("items") or []
    print(f"entries: {len(rows)}")
    hits = 0
    for r in sorted(rows, key=lambda r: (r.get("slotId") or 0)):
        e = r.get("event") or {}
        hit = e.get("id") in CLUB_EVENT_MAPS
        hits += hit
        print(f"slot {r.get('slotId')} | {r.get('startTime')} -> {r.get('endTime')} | {e.get('id')} | {e.get('mode')} | {e.get('map')}"
              f" | {e.get('modifiers') or ''}{' <-- club event map' if hit else ''}")
    print(f"club event maps listed: {hits}")


if __name__ == "__main__":
    try:
        main()
    except Fail as e:
        print(f"::error::{e}"); sys.exit(1)
