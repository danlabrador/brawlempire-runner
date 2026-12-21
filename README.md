# brawlempire-runner

The scheduled job behind the Brawl Empire club app: every 15 minutes it reads the club's member list, rosters and
battle logs from the Brawl Stars API and updates the app.

This repo holds code only. Battle history lives in a separate private repo, checked out at run time with a deploy
key, and the app's data stays in the app. It is public so the job runs on GitHub's free public-repo minutes.

- `scripts/club.py`: the refresh (history root from `DATA_DIR`)
- `scripts/bs.py`: Brawl Stars API access, with a temporary IP-locked key made and revoked each run
- `scripts/test_matches.py`: tests for grouping games into best-of-3 matches (`python3 scripts/test_matches.py`)
