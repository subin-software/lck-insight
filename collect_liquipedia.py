"""Liquipedia에서 Leaguepedia에 없는 경기 POG(MVP) 기록을 보충한다 → data/game_mvp_liquipedia.csv

Leaguepedia에 POG가 비어 있는 대회 중 Liquipedia에 기록이 있는 대회만 대상이다
(LCK 2016 Summer·2017 Spring·2017 Summer, Worlds 2019·2020). 지난 대회라 한 번만 실행하면 된다.

- Liquipedia 공식 MediaWiki API 사용 (요청 사이 2.5초 이상 대기)
- Liquipedia 자료는 CC BY-SA 3.0 라이선스이므로 앱에 출처를 표시한다
- 경기 짝 맞추기: 같은 대회에서 시작 시각이 3시간 이내이고 두 팀 이름이 맞는 경기
- 세트 순서: POG 수가 세트 수와 같고, i번째 POG가 i세트 승리 팀 선수이면 세트 번호를 붙인다.
  확인할 수 없으면 세트 번호 없이 그 경기의 POG 명단으로만 저장한다.

사용: python collect_liquipedia.py
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

import pandas as pd
import requests

from collect import DATA_DIR

API = "https://liquipedia.net/leagueoflegends/api.php"
HEADERS = {"User-Agent": "LCKInsightStudentProject/1.0 (educational, non-commercial)",
           "Accept-Encoding": "gzip"}
# Liquipedia 페이지 접두어 → 우리 데이터(Leaguepedia)의 대회 페이지 접두어
TARGETS = {
    "LCK/2016/Summer": "LCK/2016 Season/Summer",
    "LCK/2017/Spring": "LCK/2017 Season/Spring",
    "LCK/2017/Summer": "LCK/2017 Season/Summer",
    "World Championship/2019": "2019 Season World Championship",
    "World Championship/2020": "2020 Season World Championship",
}
SKIP = re.compile(r"Statistics|Stats|Points|Qualif|Content|Schedule|Regional|Wildcard|Picks|Promotion", re.I)
TZ_OFFSET = {"KST": 9, "CST": 8, "CEST": 2, "CET": 1, "BST": 1, "GMT": 0, "UTC": 0,
             "EDT": -4, "EST": -5, "PDT": -7, "PST": -8, "PT": -7}


def api(params: dict) -> dict:
    r = requests.get(API, params={**params, "format": "json"}, headers=HEADERS, timeout=60)
    r.raise_for_status()
    time.sleep(2.5)
    return r.json()


def download() -> dict[str, str]:
    """대상 대회의 하위 페이지 위키 원문을 받는다."""
    pages = {}
    for prefix in TARGETS:
        listing = api({"action": "query", "list": "allpages", "apprefix": prefix, "aplimit": 100})
        titles = [p["title"] for p in listing["query"]["allpages"] if not SKIP.search(p["title"])]
        data = api({"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                    "titles": "|".join(titles)})
        for pg in data["query"]["pages"].values():
            if "revisions" in pg:
                pages[pg["title"]] = pg["revisions"][0]["slots"]["main"]["*"]
        print(f"  {prefix}: {len(titles)}페이지", flush=True)
    return pages


def field(block: str, name: str) -> str:
    m = re.search(rf"\|{name}=([^\n]*)", block)
    return m.group(1).strip() if m else ""


def parse_time(text: str) -> datetime | None:
    m = re.match(r"([A-Za-z]+ \d{1,2}, \d{4})(?: - (\d{1,2}:\d{2}))?", text)
    if not m:
        return None
    tz = re.search(r"Abbr/([A-Z]+)", text)
    dt = datetime.strptime(f"{m.group(1)} {m.group(2) or '00:00'}", "%B %d, %Y %H:%M")
    return dt - timedelta(hours=TZ_OFFSET.get(tz.group(1), 0) if tz else 0)


def parse_matches(prefix: str, text: str) -> list[dict]:
    rows = []
    for block in re.split(r"\{\{Match\s*\n", text)[1:]:      # 경기 블록마다 (다음 경기 전까지)
        mvp = field(block, "mvp")
        if not mvp:
            continue
        names = [n.split("{{!}}")[-1].strip() for n in mvp.split(",") if n.strip()]
        winners = [int(w) for w in re.findall(r"\|winner=(\d)", block)]
        teams = [re.sub(r"\s+", " ", t).strip().lower()
                 for t in re.findall(r"\|opponent\d=\{\{TeamOpponent\|([^}|]*)", block)]
        rows.append({"prefix": prefix, "time": parse_time(field(block, "date")), "teams": teams,
                     "pogs": names, "map_winners": winners})
    return rows


def team_keys(name: str, short: dict) -> set[str]:
    base = name.lower()
    keys = {base, base.split(" (")[0], re.sub(r"[^a-z0-9]", "", base)}
    if isinstance(short.get(name), str):
        keys.add(short[name].lower())
    return keys


def main() -> None:
    print("[Liquipedia POG 보충 수집]", flush=True)
    raw = download()
    lp = [m for title, text in raw.items() for prefix in TARGETS if title.startswith(prefix)
          for m in parse_matches(prefix, text)]
    print(f"  POG가 적힌 경기 {len(lp)}개", flush=True)

    sched = pd.read_csv(DATA_DIR / "schedule.csv", low_memory=False)
    sched["t"] = pd.to_datetime(sched["datetime_utc"], errors="coerce")
    games = pd.read_csv(DATA_DIR / "games.csv", low_memory=False)
    players = pd.read_csv(DATA_DIR / "players.csv", low_memory=False)
    teams = pd.read_csv(DATA_DIR / "teams.csv")
    short = dict(zip(teams["team"], teams["short"]))

    # 경기별로 뛴 선수 이름(괄호 뗀 소문자) 모음
    gp = players.merge(games[["game_id", "match_id"]], on="game_id")
    roster_of = gp.assign(n=gp["player"].str.split(" (", regex=False).str[0].str.lower())         .groupby("match_id")["n"].apply(set).to_dict()

    out, unmatched = [], 0
    for m in lp:
        pool = sched[sched["page"].str.startswith(TARGETS[m["prefix"]], na=False)]
        if m["time"] is not None:
            pool = pool[(pool["t"] - m["time"]).abs() <= pd.Timedelta(hours=3)]
        hit = pool[pool.apply(lambda r: all(any(t in team_keys(x, short) or t in x.lower()
                                                     for x in (r["team1"], r["team2"])) for t in m["teams"]),
                              axis=1)] if len(pool) else pool
        if len(hit) != 1:
            # 팀 약칭(dwg, ig 등)이 안 맞으면: 이 대회에서 POG 선수들이 실제로 뛴 경기 중 시각이 가장 가까운 경기
            names = {n.split(" (")[0].lower() for n in m["pogs"]}
            full = sched[sched["page"].str.startswith(TARGETS[m["prefix"]], na=False)]
            cand = full[full["match_id"].map(lambda mid: names <= roster_of.get(mid, set()))]
            if m["time"] is not None and len(cand):
                gap = (cand["t"] - m["time"]).abs()
                cand = cand[gap == gap.min()] if gap.min() <= pd.Timedelta(hours=3) else cand.iloc[0:0]
            hit = cand
        if len(hit) != 1:
            unmatched += 1
            continue
        match = hit.iloc[0]
        mg = games[games["match_id"] == match["match_id"]].sort_values("game_in_match")
        mp = players[players["game_id"].isin(mg["game_id"])]
        by_name = {}
        for p, team in zip(mp["player"], mp["team"]):
            by_name.setdefault(p.split(" (")[0].lower(), (p, team))
        resolved = [by_name.get(n.split(" (")[0].lower(), (n, None)) for n in m["pogs"]]
        # 세트 순서 확인: i번째 POG가 i세트 승리 팀 선수인가
        ordered = len(resolved) == len(mg) and all(
            team is not None and team == g["win_team"] for (p, team), (_, g) in zip(resolved, mg.iterrows()))
        for i, (p, _) in enumerate(resolved):
            g = mg.iloc[i] if ordered else None
            out.append({"match_id": match["match_id"], "page": match["page"],
                        "game_in_match": int(g["game_in_match"]) if ordered else None,
                        "game_id": g["game_id"] if ordered else None, "pog": p, "source": "liquipedia"})
    df = pd.DataFrame(out)
    df.to_csv(DATA_DIR / "game_mvp_liquipedia.csv", index=False, encoding="utf-8")
    n_ordered = df.dropna(subset=["game_in_match"])["match_id"].nunique() if len(df) else 0
    print(f"  저장: game_mvp_liquipedia.csv ({len(df)}행, 경기 {df['match_id'].nunique() if len(df) else 0}개 "
          f"중 세트 순서 확인 {n_ordered}개, 짝을 못 찾은 경기 {unmatched}개)", flush=True)


if __name__ == "__main__":
    main()
