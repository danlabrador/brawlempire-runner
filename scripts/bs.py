"""Shared pieces for the Brawl Empire cloud jobs: the developer-portal key dance (keys are IP-locked and runners
change IP), the Brawl Stars API, compact battle records, stats, and signed calls to the club app's ingest API.
Standard library only. Never prints the password, the session token, the key or the ingest secret."""
import base64, hashlib, hmac, http.cookiejar, json, os, re, statistics, sys, time, urllib.error, urllib.parse, urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

PORTAL = "https://developer.brawlstars.com/api"
API = "https://api.brawlstars.com/v1"
MODES = ["gemGrab", "brawlBall", "heist", "hotZone", "knockout", "bounty"]
APP = os.environ.get("APP_URL", "https://brawlempire.pages.dev").rstrip("/")


class Fail(Exception):
    pass


def mask(value):
    """Tell GitHub Actions to hide this value if it ever reaches the log."""
    if value and os.environ.get("GITHUB_ACTIONS"):
        print(f"::add-mask::{value}", flush=True)


class Portal:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def post(self, path, body):
        req = urllib.request.Request(PORTAL + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
        for attempt in range(3):
            try:
                with self.opener.open(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                return self._fail(path, e)
            except (OSError, ValueError) as e:   # timeouts, resets, DNS, a non-JSON reply
                if attempt == 2:
                    raise Fail(f"portal {path}: {type(e).__name__}") from None
                time.sleep(5)

    @staticmethod
    def _fail(path, e):
        try:
            d = json.loads(e.read() or b"{}")
        except ValueError:
            d = {}
        reason = (d.get("status") or {}).get("message") if isinstance(d.get("status"), dict) else None
        raise Fail(f"portal {path}: HTTP {e.code} {reason or d.get('reason') or ''}".strip()) from None

    def login(self, email, password):
        d = self.post("/login", {"email": email, "password": password})
        token = d.get("temporaryAPIToken") or ""
        mask(token)
        try:
            part = token.split(".")[1]
            payload = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        except (IndexError, ValueError):
            raise Fail("portal login: no session token in the reply (wrong password, or the portal changed)") from None
        ips = [c.split("/")[0] for lim in payload.get("limits") or [] if isinstance(lim, dict) for c in lim.get("cidrs") or []]
        if not ips:
            raise Fail("portal login: the session token carries no client IP")
        return ips[0]

    def keys(self):
        return self.post("/apikey/list", {}).get("keys") or []

    def revoke(self, key_id):
        self.post("/apikey/revoke", {"id": key_id})

    def create(self, name, ip):
        body = {"name": name, "description": "Temporary key for the Draft Playbook refresh; deleted when the run ends",
                "cidrRanges": [ip], "scopes": None}
        d = self.post("/apikey/create", body)
        key = d.get("key") if isinstance(d.get("key"), dict) else {}
        if not key.get("key") or not key.get("id"):
            status = d.get("status") if isinstance(d.get("status"), dict) else {}
            raise Fail(f"portal create key: {status.get('message') or d.get('description') or 'no key in the reply'}")
        mask(key["key"])
        return key


def api_get(path, key, key_ip):
    req = urllib.request.Request(API + path, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    what = "battle log" if path.endswith("/battlelog") else "profile"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                d = json.loads(e.read() or b"{}")
            except ValueError:
                d = {}
            reason, msg = d.get("reason", ""), d.get("message", "")
            if e.code == 403 and attempt < 3:   # a brand-new key can take a moment to start working
                time.sleep(3)
                continue
            # tell the three 403 causes apart: wrong IP (the message names the IP the API saw), bad key scope, or something else
            seen = re.search(r"from IP ([0-9a-fA-F.:]+)", msg)
            hint = f"; key made for {key_ip}, API saw {seen.group(1)}" if seen else ""
            raise Fail(f"API {what}: HTTP {e.code} {reason}{hint}".strip()) from None
        except (OSError, ValueError) as e:
            if attempt == 3:
                raise Fail(f"API {what}: {type(e).__name__}") from None
            time.sleep(5)


def compact(item, me, polled=None):
    """One battle from the player's side, keeping only what stats and later analysis need."""
    bt, ev = item.get("battle") or {}, item.get("event") or {}
    teams = bt.get("teams") or []
    ids = lambda ps: [(p.get("brawler") or {}).get("id") for p in ps]
    bans = lambda ps: [(p.get("bannedBrawler") or {}).get("id") for p in ps if p.get("bannedBrawler")]
    rec = {"type": bt.get("type"), "mode": ev.get("mode") or bt.get("mode"), "mapId": ev.get("id"), "map": ev.get("map"),
           "result": bt.get("result"), "rank": bt.get("rank"), "trophyChange": bt.get("trophyChange"), "duration": bt.get("duration")}
    mine = next((i for i, t in enumerate(teams) if any(p.get("tag") == me for p in t)), None)
    if mine is not None:
        p = next(p for p in teams[mine] if p.get("tag") == me)
        b = p.get("brawler") or {}
        rec.update(brawler=b.get("id"), power=b.get("power"), trophies=b.get("trophies"),
                   ban=(p.get("bannedBrawler") or {}).get("id"),
                   team=ids([q for q in teams[mine] if q.get("tag") != me]), teamBans=bans([q for q in teams[mine] if q.get("tag") != me]),
                   opp=ids([q for i, t in enumerate(teams) if i != mine for q in t]),
                   oppBans=bans([q for i, t in enumerate(teams) if i != mine for q in t]))
        # a battle log is written from the polled player's side; flip the result when that player was on the other team
        if polled and polled != me and rec["result"] in ("victory", "defeat"):
            theirs = next((i for i, t in enumerate(teams) if any(q.get("tag") == polled for q in t)), mine)
            if theirs != mine:
                rec["result"] = "defeat" if rec["result"] == "victory" else "victory"
    else:
        for p in bt.get("players") or []:
            if p.get("tag") == me:
                b = p.get("brawler") or {}
                rec.update(brawler=b.get("id"), power=b.get("power"), trophies=b.get("trophies"))
    return {k: v for k, v in rec.items() if v not in (None, [], "")}




# Club events (Mega Pig, Mega Tree) are defined in the club app by the club's officers: name, start, end, tickets and
# maps. The API has no marker for them: an attack comes back as a 3v3 "ranked" battle with no trophy change, on one of
# the event's own event ids. Other trophy-less 3v3 pools run at the same time and ids are reused on other days, so both
# the map list and the times matter.
# "tickets": given to each member at the start, and again every 24 hours unless "refill" is "once" (Mega Pig: 6 at the
# start; Mega Tree: 3 a day); unused ones carry over. Games played with no
# ticket left still show up in the log (joining clubmates) but the game doesn't count them: checked against the in-game
# screen for 19 members on 22 Dec 2026.
API_TIME = "%Y%m%dT%H%M%S.000Z"
DAY_MS = 86_400_000


def api_time(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime(API_TIME)


def event_from_app(e):
    return {"id": e["id"], "start": api_time(e["start"]), "end": api_time(e["end"]), "tickets": e["tickets"], "refill": e.get("refill") or "daily",
            "days": max(1, -(-(e["end"] - e["start"]) // DAY_MS)), "maps": set(e["maps"])}


def needs_count(e, now_ms):
    """Count an event while it runs and for 2 hours after, then freeze it, so later leavers and joiners don't change
    a finished result; count it again only when an officer changes what is counted ("v": the definition last counted)."""
    return e["start"] <= now_ms and (now_ms < e["end"] + 7_200_000 or (e.get("counted") or 0) < e["end"] or e.get("v") != e["updated"])


def count_event(e, data, current, failed, now_ms):
    """The result to store for one event from the app. A finished event is recounted for the people who were in the
    club when it ended (its stored roster), not for today's members. None: nothing worth storing."""
    kept = e.get("roster") if now_ms >= e["end"] + 7_200_000 else None
    roster = kept or current
    ev = event_from_app(e)
    if e.get("auto"):
        maps = event_maps(ev, data)
        # a finished event keeps the maps it was counted with, whatever later events added
        # picked last run for the same definition; anything but a list of map ids is ignored, never a crash
        last = e.get("picked") if e.get("v") == e["updated"] else None
        same = [i for i in last if isinstance(i, int)] if isinstance(last, list) else []
        ev["maps"] = set(e["picked"] if kept and e.get("picked") else auto_maps(maps, e.get("known") or [], same))
        # games on a map 5 times busier than the week before that isn't counted: maybe attacks, so nobody is called out
        ev["unsure"] = {m["id"] for m in maps if m["jump"]} - ev["maps"]
    out = build_event(ev, data, [t for t in roster if kept or t not in failed])
    if kept and not out["by"]:
        return None   # its history has been pruned: keep the stored result
    return {**out, "roster": roster, "picked": sorted(ev["maps"]), "v": e["updated"]}


def no_trophy_3v3(r):
    return (r.get("type") == "ranked" and r.get("trophyChange") is None and r.get("mapId")
            and len(r.get("team") or []) == 2 and len(r.get("opp") or []) == 3)


def is_attack(ev, t, r):
    return (ev["start"] <= t < ev["end"] and r.get("type") == "ranked"
            and r.get("trophyChange") is None and r.get("mapId") in ev["maps"])


def tickets_given(ev, t):
    if ev["refill"] == "once":
        return ev["tickets"]
    at = lambda s: datetime.strptime(s, "%Y%m%dT%H%M%S.%fZ")
    return ev["tickets"] * min(ev["days"], (at(t) - at(ev["start"])).days + 1)


def event_maps(ev, data):
    """Maps to offer the officers: every map with trophy-less 3v3 games during the event, with how many games and
    players, and how many such games it had in the 7 days before. An event's own maps have none before."""
    week = (datetime.strptime(ev["start"], API_TIME) - timedelta(days=7)).strftime(API_TIME)
    seen = {}
    for tag, recs in data.items():
        for t, r in recs.items():
            if not (week <= t < ev["end"]) or not no_trophy_3v3(r):
                continue
            m = seen.setdefault(r["mapId"], {"id": r["mapId"], "name": r.get("map"), "mode": r.get("mode"), "games": 0, "before": 0, "who": set()})
            if t >= ev["start"]:
                m["games"] += 1; m["who"].add(tag)
            else:
                m["before"] += 1
    out = [{**{k: v for k, v in m.items() if k != "who"}, "players": len(m["who"])} for m in seen.values() if m["games"]]
    return sorted(mark_new(out), key=lambda m: (m["before"] > 0, -m["games"], m["id"]))[:40]


KNOWN_EVENT_MAPS = {15000367}   # Goldarm Gulch: Mega Pig, Nov 2026, before events were kept in the app
NEW_MAP_PLAYERS = 3
NEW_RATIO, CLUB_RATIO, BASELINE_MAPS = 5, 3, 3


def mark_new(maps):
    """Sets two flags on each of event_maps(). "jump": at least 5 times its no-trophy 3v3 games of the week before.
    "new": that, and also 3 times what the club's other maps gained (the median, over at least 3 other maps with 3 or
    more games the week before). Every map is played more as an event goes on (on Mega Tree ordinary maps went from
    1.7 to 4 times the week before in 30 hours), so a fixed multiple lets ordinary maps creep in; the second bar rises
    with them. A map is left out of its own comparison, so with few busy maps the bar stays at 5 times. Not "none
    before": one stray game must not hide a real event map. Event maps had no games before on both events checked."""
    rises = [(m["id"], m["games"] / m["before"]) for m in maps if m["before"] >= 3]
    for m in maps:
        others = [r for i, r in rises if i != m["id"]]
        bar = max(NEW_RATIO, CLUB_RATIO * statistics.median(others)) if len(others) >= BASELINE_MAPS else NEW_RATIO
        m["jump"] = m["games"] >= NEW_RATIO * m["before"]
        m["new"] = m["games"] >= bar * m["before"]
    return maps


def looks_new(m):
    return m["new"]


def auto_maps(maps, known, kept=()):
    """The maps to count when the officers leave it to us. maps: event_maps(). A map from an earlier club event counts
    as soon as it is played. A map that looks new counts once 3 members have played it: on ordinary days odd maps with
    one or two players look new too (checked on 13 to 19 Dec 2026). kept: maps already picked for this version of the
    event; they stay, because the bar for "new" rises as the event goes on and a pick must not come and go."""
    known = set(known) | KNOWN_EVENT_MAPS
    return sorted({m["id"] for m in maps if m["id"] in known or (looks_new(m) and m["players"] >= NEW_MAP_PLAYERS)} | set(kept))


def build_event(ev, data, tags):
    """One club event: each given member's attacks, oldest first, including members with none. Left out: members
    whose saved games don't reach back to the start. Pass only members whose battle log was read this run. Either way,
    someone who couldn't be checked must not look like someone with no attacks. data is
    {tag: {battleTime: record}}. "other" counts their other games since the start, so someone who was online but
    didn't attack can be told apart from someone who hasn't played."""
    by = {}
    for tag in tags:
        recs = data.get(tag, {})
        # no saved game from before the start: their log may not reach back that far, so claim nothing about them
        if not recs or min(recs) >= ev["start"]:
            continue
        attacks, other, used, unsure = [], 0, 0, 0   # unsure: games on a map that looks new but isn't counted yet
        for t, r in sorted(recs.items()):
            if is_attack(ev, t, r):
                counts = used < tickets_given(ev, t)   # "c": spent a ticket, so it counts
                used += counts
                attacks.append({"c": counts, "t": t, "r": {"victory": "w", "defeat": "l"}.get(r.get("result"), "d"), "map": r.get("map")})
            elif ev["start"] <= t < ev["end"]:
                other += 1
                unsure += r.get("mapId") in ev.get("unsure", ()) and bool(no_trophy_3v3(r))
        by[tag] = {"attacks": attacks, "other": other, **({"unsure": unsure} if unsure else {})}
    return {"id": ev["id"], "by": by, "maps": event_maps(ev, data)}


RESULTS = {"victory": "w", "defeat": "l"}
GAMES_DAYS = 180
LOG_MAX = 1500   # games per member in build_log: about 270 KB


def build_log(battles):
    """One player's ranked draft games (same filter as build_stats), newest GAMES_DAYS days, oldest first, for the
    member's own stats page: t battle time (UTC, the API's format), m mode, map id, mn map name, b brawler, ban, r w|l,
    k ranked tier (13 = Mythic I), tm teammates' brawlers, op the enemy's brawlers."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=GAMES_DAYS)
    out = []
    for t in sorted(battles):
        r = battles[t]
        if r.get("type") != "soloRanked" or r.get("mode") not in MODES or not r.get("mapId") or not r.get("brawler") or r.get("result") not in RESULTS:
            continue
        try:
            if datetime.strptime(t, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=timezone.utc) < cutoff:
                continue
        except ValueError:   # one odd key must never stop the hourly club update
            continue
        g = {"t": t, "m": r["mode"], "map": r["mapId"], "b": r["brawler"], "r": RESULTS[r["result"]]}
        if r.get("map"): g["mn"] = r["map"]
        if r.get("ban"): g["ban"] = r["ban"]
        if isinstance(r.get("trophies"), int) and 1 <= r["trophies"] <= 22: g["k"] = r["trophies"]
        if r.get("team"): g["tm"] = r["team"]
        if r.get("opp"): g["op"] = r["opp"]
        out.append(g)
    return out[-LOG_MAX:]   # bounds one member's row and request whatever their pace


MATCH_GAP = 8 * 60   # seconds; the club app's stats-report.js groups matches by the same rule


def draft_of(r):
    """What stays fixed for a whole ranked match: the player's ban, teammates and enemies. None when the record lacks
    teammates or enemies (the API sometimes omits the player's team)."""
    if not r.get("team") or not r.get("opp"):
        return None
    return (r.get("ban"), tuple(sorted(map(str, r["team"]))), tuple(sorted(map(str, r["opp"]))))


def ranked_matches(battles):
    """Solo ranked games in the six ranked modes with a win or loss, grouped into matches. A match is best of 3 on one
    map: games on the same map and mode with the same draft (ban, teammates, enemies), each starting within MATCH_GAP
    of the last, until a side has 2 wins. The draft is made once per match and kept for every game (281 of 282
    multi-game matches in the club's history; the one exception was two Diamond matches back to back, told apart by
    the draft). The same rule as matches() in the club app's stats-report.js, so the two agree. A match carries the
    first of its games that names the brawler and team (rec), its first and last game times, its game count, and its
    result (more wins than losses is a victory, otherwise a defeat, as stats-report.js reads it). Keys may be "time"
    or "time|tag" (the club's merged history): each tag's games are grouped on their own. The battle log has no match
    id, so this is a close reading, not a certainty."""
    out, cur = [], {}
    for key in sorted(battles):
        r = battles[key]
        if not isinstance(r, dict) or r.get("type") != "soloRanked" or r.get("mode") not in MODES or not r.get("mapId"):
            continue
        if r.get("result") not in ("victory", "defeat"):   # draws: the app's game log leaves them out too
            continue
        t, _, who = key.partition("|")
        try:
            at = datetime.strptime(t, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:   # one odd key must never stop the hourly update
            continue
        d, m = draft_of(r), cur.get(who)
        if not (m and m["map"] == r["mapId"] and m["mode"] == r["mode"] and at - m["last"] <= MATCH_GAP
                and m["w"] < 2 and m["l"] < 2 and (d is None or m["draft"] is None or d == m["draft"])):
            m = cur[who] = {"t": t, "rec": r, "map": r["mapId"], "mode": r["mode"], "w": 0, "l": 0, "n": 0, "draft": d}
            out.append(m)
        if m["draft"] is None:
            m["draft"] = d
        if not (m["rec"].get("brawler") and m["rec"].get("team")) and r.get("brawler") and r.get("team"):
            m["rec"] = r
        m["last"], m["last_t"], m["n"] = at, t, m["n"] + 1
        m["w" if r["result"] == "victory" else "l"] += 1
    return [{"t": m["t"], "last_t": m["last_t"], "n": m["n"], "rec": m["rec"],
             "result": "victory" if m["w"] > m["l"] else "defeat"} for m in out]


def build_games(by_member):
    """The club's ranked draft matches (ranked_matches, the same filter as build_stats), newest GAMES_DAYS days: one
    entry per match, since the draft is made once per match. Two members on the same team in the same match are one
    entry listing both tags in "by". t is the match's first game; team is the three brawlers sorted; rank is the
    API's ranked tier for that game (13 = Mythic I). The app counts the matches whose team matches a strategy."""
    cutoff = (time.time() - GAMES_DAYS * 86400) * 1000
    ms_of = lambda t: int(datetime.strptime(t, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
    found = {}   # (map, team, enemies) -> entries; one match seen from two members' logs is one entry
    for tag, battles in by_member.items():
        for m in ranked_matches(battles):
            r = m["rec"]
            team = [r.get("brawler"), *(r.get("team") or [])]
            if len(team) != 3 or not all(team) or ms_of(m["last_t"]) < cutoff:
                continue
            ms = ms_of(m["t"])
            key = (str(r["mapId"]), tuple(sorted(str(b) for b in team)), tuple(sorted(str(b) for b in r.get("opp") or [])))
            # a member's log can miss game 1 (the API keeps 25 battles), so their copy of the match starts later:
            # the same map, team and enemies within MATCH_GAP * 2 of another member's copy is the same match
            g = next((x for x in found.get(key, []) if abs(x["t"] - ms) <= MATCH_GAP * 2000), None)
            if g is None:
                g = {"t": ms, "map": key[0], "res": RESULTS[m["result"]], "team": list(key[1]), "by": [], "_n": 0}
                found.setdefault(key, []).append(g)
            if m["n"] > g["_n"]:   # the fullest copy has the right start and result
                g.update(t=min(g["t"], ms), res=RESULTS[m["result"]], _n=m["n"])
                if isinstance(r.get("trophies"), int) and 1 <= r["trophies"] <= 22:
                    g["rank"] = r["trophies"]
            if tag not in g["by"]:
                g["by"].append(tag)
    games = sorted((g for gs in found.values() for g in gs), key=lambda g: (g["t"], g["map"], g["team"]))
    for g in games:
        del g["_n"]
    return {"games": games}


def build_stats(battles):
    """Records by match (ranked_matches): solo ranked, the six ranked modes. Same shape as brawl-playbook/scripts/refresh_stats.py, which counted games."""
    rec = lambda: defaultdict(lambda: [0, 0])
    per_map, per_mode, overall = defaultdict(rec), defaultdict(rec), rec()
    bans_map, bans_all, seen = defaultdict(Counter), Counter(), []
    first = last = None
    for m in ranked_matches(battles):   # one draft per match, so one count per match
        r, t = m["rec"], m["t"]
        if not r.get("brawler"):
            continue
        mid = str(r["mapId"])
        if mid not in seen:
            seen.append(mid)
        if r.get("ban"):
            bans_map[mid][r["ban"]] += 1
            bans_all[r["ban"]] += 1
        k = 0 if m["result"] == "victory" else 1
        for d in (per_map[mid], per_mode[r["mode"]], overall):
            d[r["brawler"]][k] += 1
        first, last = min(first or t, t), max(last or t, t)

    def block(d, bans=None):
        picks = sorted(([i, w, l] for i, (w, l) in d.items()), key=lambda x: (-(x[1] + x[2]), -x[1]))
        out = {"w": sum(x[1] for x in picks), "l": sum(x[2] for x in picks), "picks": picks}
        if bans is not None:
            out["bans"] = [[i, n] for i, n in bans.most_common()]
        return out

    day = lambda t: f"{t[:4]}-{t[4:6]}-{t[6:8]}" if t else None
    return {"range": {"from": day(first), "to": day(last)},
            "overall": block(overall, bans_all),
            "maps": {m: block(per_map[m], bans_map[m]) for m in seen},
            "modes": {m: block(per_mode[m]) for m in MODES}}




class KeySession:
    """Signs in, removes this job's leftover keys (by prefix), makes a key for this runner, revokes it on exit."""
    def __init__(self, prefix):
        self.prefix, self.portal, self.key, self.ip = prefix, Portal(), None, None
    def __enter__(self):
        email, password = os.environ.get("BS_DEV_EMAIL", ""), os.environ.get("BS_DEV_PASSWORD", "")
        if not (email and password):
            raise Fail("BS_DEV_EMAIL and BS_DEV_PASSWORD must be set")
        mask(password)
        self.ip = self.portal.login(email, password)
        for k in self.portal.keys():
            if str(k.get("name", "")).startswith(self.prefix):
                self.portal.revoke(k["id"])
        self.key = self.portal.create(self.prefix + (os.environ.get("GITHUB_RUN_ID") or str(int(time.time()))), self.ip)
        return self
    def get(self, path):
        return api_get(path, self.key["key"], self.ip)
    def __exit__(self, *exc):
        try:
            if self.key: self.portal.revoke(self.key["id"])
        except Exception:
            print("warning: temporary key not deleted; the next run of this job removes it", file=sys.stderr)
        return False


def canon(tag):
    return str(tag or "").strip().upper().lstrip("#").replace("O", "0")


def player_path(tag):
    return "/players/" + urllib.parse.quote("#" + canon(tag))


def ingest(method, path, body=None):
    """Signed call to the club app: HMAC over time, method, path and body; the app refuses anything older than 5 minutes."""
    secret = os.environ.get("INGEST_SECRET", "")
    if not secret:
        raise Fail("INGEST_SECRET must be set")
    mask(secret)
    text = json.dumps(body, separators=(",", ":")) if body is not None else ""
    t = str(int(time.time() * 1000))
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode(), f"{t}\n{method}\n{path}\n{text}".encode(), hashlib.sha256).digest()).decode().rstrip("=")
    req = urllib.request.Request(APP + path, data=text.encode() if text else None, method=method,
                                 headers={"X-BE-Time": t, "X-BE-Sig": sig, "Content-Type": "application/json", "User-Agent": "brawlempire-jobs"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code >= 500 and attempt < 2:
                time.sleep(5); continue
            raise Fail(f"club app {path}: HTTP {e.code}") from None
        except OSError as e:
            if attempt == 2:
                raise Fail(f"club app {path}: {type(e).__name__}") from None
            time.sleep(5)
