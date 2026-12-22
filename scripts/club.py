"""Hourly: the club's member list, every member's profile (roster) and battle log. Keeps a compact history here,
then sends the club app the member list (the source of truth for who still has access), rosters, and precomputed
stats for the whole club and for each member. The app never computes stats itself."""
import gzip, json, os, sys, urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bs import Fail, KeySession, needs_count, count_event, build_games, build_log, build_stats, canon, compact, ingest, player_path

# the battle history lives in a separate private repo, checked out at DATA_DIR (default: this repo, as before)
ROOT = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent.parent).resolve()
CLUB = canon(os.environ.get("CLUB_TAG", "2GGVU80RR"))
KEEP_MONTHS = 12


def load():
    data = defaultdict(dict)   # tag -> {battleTime: record}
    for f in sorted((ROOT / "history").glob("*.json")):
        for tag, recs in json.loads(f.read_text()).items():
            data[tag].update(recs)
    return data


def save_new(new):
    """new: {tag: {battleTime: record}}. Rewrites only the months that gained battles. Returns how many were new."""
    by_month = defaultdict(lambda: defaultdict(dict))
    for tag, recs in new.items():
        for t, r in recs.items():
            by_month[f"{t[:4]}-{t[4:6]}"][tag][t] = r
    added = 0
    for month, tags in by_month.items():
        f = ROOT / "history" / f"{month}.json"
        cur = json.loads(f.read_text()) if f.exists() else {}
        before = added
        for tag, recs in tags.items():
            mine = cur.setdefault(tag, {})
            for t, r in recs.items():
                if t not in mine:
                    mine[t] = r
                    added += 1
        if added != before:
            f.parent.mkdir(exist_ok=True)
            tmp = f.with_suffix(".tmp")   # written whole, then swapped in, so a crash never leaves half a file
            tmp.write_text(json.dumps({k: dict(sorted(v.items())) for k, v in sorted(cur.items())}, separators=(",", ":")) + "\n")
            tmp.replace(f)
    return added


def save_raw(raw):
    """raw: [{"tag", "item"}], the API's battle log entries exactly as returned, for fields compact() drops (so a marker
    found later, such as Mega Pig's, can still be applied to games played before it was known). One gzip file per run,
    written once and never rewritten (a failed push can repeat rows: dedup on tag + battleTime). Git keeps pruned
    files in its history, so the repo grows by roughly 25-60 MB a year. Returns how many."""
    if not raw or not os.environ.get("DATA_DIR"):   # raw keeps tags and names: only ever in the private checkout
        return 0
    now = datetime.now(timezone.utc)
    d = ROOT / "raw" / now.strftime("%Y-%m-%d")
    d.mkdir(parents=True, exist_ok=True)
    f = d / (now.strftime("%H%M%S-%f") + ".jsonl.gz")
    tmp = d / (f.name + ".part")   # removed by the commit step if a crash leaves it
    with gzip.open(tmp, "wt") as out:
        for r in raw:
            out.write(json.dumps(r, separators=(",", ":")) + "\n")
    tmp.replace(f)
    return len(raw)


def cutoff_month():
    return (datetime.now(timezone.utc).replace(day=1) - timedelta(days=31 * KEEP_MONTHS)).strftime("%Y-%m")


def prune():
    cutoff = cutoff_month()
    for f in (ROOT / "history").glob("*.json"):
        if f.stem < cutoff:
            f.unlink()
    for d in (ROOT / "raw").glob("*"):
        if d.is_dir() and d.name[:7] < cutoff:
            for f in d.iterdir():
                f.unlink()
            d.rmdir()


def chunks(items, n):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def size_chunks(items, limit=100_000):
    """Groups (key, value) pairs into requests of about `limit` bytes of JSON, so no one request costs the app's
    ingest more CPU than the free plan allows. A key larger than the limit goes alone."""
    part, size = [], 0
    for k, v in items:
        n = len(json.dumps(v, separators=(",", ":")))
        if part and size + n > limit:
            yield part
            part, size = [], 0
        part.append((k, v)); size += n
    if part:
        yield part


def main():
    # with DATA_DIR set (the public runner), the private history must be there; never rebuild stats from one fetch
    if os.environ.get("DATA_DIR") and not any((ROOT / "history").glob("*.json")):
        raise Fail("DATA_DIR has no history files; refusing to overwrite the club's stats")
    with KeySession("gh-club-") as s:
        club = s.get("/clubs/" + urllib.parse.quote("#" + CLUB))
        members = club.get("members") or []
        had = load()
        rosters, new, failed, gaps, ranked, raw = [], {}, [], [], {}, []
        oldest = cutoff_month()
        first_raw = not (ROOT / "raw").exists()   # the first run keeps every battle in the logs, not only the new ones
        for m in members:
            tag = canon(m["tag"])
            try:
                prof = s.get(player_path(tag))
                log = s.get(player_path(tag) + "/battlelog")
            except Fail:
                failed.append(tag)
                continue
            # the profile's ranked tier is current; a battle's tier is the one the game was played at, so it lags a promotion
            if isinstance(prof.get("rankedRank"), int):
                ranked[tag] = {"rank": prof["rankedRank"], "elo": prof.get("rankedElo"), "best": prof.get("highestSeasonRankedRank")}
            rosters.append({"tag": tag, "brawlers": {str(b["id"]): {"name": b.get("name"), "power": b.get("power")} for b in prof.get("brawlers") or []}})
            # battles older than the kept window would be pruned and re-added every run, so they are skipped
            items = [it for it in log.get("items") or [] if it.get("battleTime") and f"{it['battleTime'][:4]}-{it['battleTime'][4:6]}" >= oldest]
            recs = {it["battleTime"]: compact(it, "#" + tag) for it in items}
            if had.get(tag) and len(items) >= 25 and not any(t in had[tag] for t in recs):
                gaps.append(m.get("name") or tag)
            new[tag] = recs
            raw += [{"tag": tag, "item": it} for it in items if first_raw or it["battleTime"] not in had.get(tag, {})]

    kept_raw = save_raw(raw)   # before history: if this fails, the next run still sees these battles as new
    added = save_new(new)
    prune()
    data = load()
    current = [canon(m["tag"]) for m in members]
    stats = {"club": build_stats({f"{t}|{tag}": r for tag in current for t, r in data.get(tag, {}).items()})}
    for tag in current:
        stats["p:" + tag] = {**build_stats(data.get(tag, {})), "log": build_log(data.get(tag, {}))}
        if tag in ranked: stats["p:" + tag]["ranked"] = ranked[tag]
    stats["games"] = build_games({tag: data.get(tag, {}) for tag in current})
    try:   # an extra page: a fault here must not stop the member list, which decides who has access
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        for e in ingest("GET", "/api/ingest/events"):
            if needs_count(e, now_ms):
                counted = count_event(e, data, current, failed, now_ms)
                if counted:
                    stats["event:" + e["id"]] = counted
    except Exception as e:
        print(f"::warning::The club event was not updated ({type(e).__name__})", flush=True)

    r = ingest("POST", "/api/ingest/club", {
        "complete": True, "memberCount": len(members), "name": club.get("name"), "badge": club.get("badgeId"),
        "members": [{"tag": canon(m["tag"]), "name": m.get("name"), "role": m.get("role"), "trophies": m.get("trophies"), "icon": (m.get("icon") or {}).get("id")} for m in members]})
    for part in chunks(rosters, 10):
        ingest("POST", "/api/ingest/rosters", {"rosters": part})
    for part in size_chunks(list(stats.items())):
        ingest("POST", "/api/ingest/stats", {"stats": dict(part)})
    if gaps:
        print(f"::warning::All 25 games were new for {len(gaps)} member(s), so some earlier games were probably missed", flush=True)
    club_rec = stats["club"]["overall"]
    print(f"club {len(members)} members ({r.get('removed', 0)} lost access, {r.get('missingOnce', 0)} missing once); "
          f"{len(failed)} profile(s) failed; {added} new battles ({kept_raw} raw kept); club ranked record {club_rec['w']}-{club_rec['l']}; "
          f"{len(stats['games']['games'])} ranked games listed")


if __name__ == "__main__":
    try:
        main()
    except Fail as e:
        print(f"club refresh failed: {e}", file=sys.stderr)
        sys.exit(1)
