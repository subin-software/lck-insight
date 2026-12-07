"""data/ 폴더의 CSV를 읽고 분석하기 좋은 형태로 다듬는 함수 모음.

모든 로딩은 st.cache_data 로 캐시해서 앱이 켜진 동안 한 번만 읽는다.
"""
from pathlib import Path

import pandas as pd
import streamlit as st

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
KST_OFFSET = pd.Timedelta(hours=9)


@st.cache_data
def load_csv(name: str) -> pd.DataFrame:
    """data/<name>.csv 를 읽는다. 파일이 없으면 빈 DataFrame을 돌려준다."""
    path = DATA_DIR / f"{name}.csv"
    if not path.exists():
        return pd.DataFrame()
    # 패치 번호는 문자열로 읽는다 (숫자로 읽으면 '26.10'이 26.1이 되어 '26.1'과 섞인다)
    return pd.read_csv(path, encoding="utf-8-sig", low_memory=False, dtype={"patch": str})


def has_data() -> bool:
    return (DATA_DIR / "games.csv").exists()


def _to_kst(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, errors="coerce") + KST_OFFSET


def load_update_log() -> pd.DataFrame:
    return load_csv("update_log")


@st.cache_data
def load_tournaments() -> pd.DataFrame:
    df = load_csv("tournaments").copy()
    if df.empty:
        return df
    df["year"] = pd.to_numeric(df["year"], errors="coerce").astype("Int64")
    df["date_start"] = pd.to_datetime(df["date_start"], errors="coerce")
    df["split"] = df["split"].fillna("")
    # 2025년부터 LCK는 한 시즌제: Leaguepedia가 'Rounds 1-2', 'Rounds 3-5'처럼 나눈 정규 라운드와
    # Road to MSI·플레이인·플레이오프를 하나의 'LCK' 시즌으로 묶고, LCK Cup만 따로 둔다
    new_format = (df["scope"] == "LCK") & (df["year"] >= 2025)
    df.loc[new_format, "split"] = df.loc[new_format, "split"].map(lambda s: "LCK Cup" if s == "Cup" else "LCK")
    df["stage"] = df["page"].map(_stage_of)
    return df


def _stage_of(page: str) -> str:
    """대회 페이지 이름으로 정규 시즌 / 플레이오프 등을 구분한다."""
    p = page.lower()
    if "playoff" in p or "finals" in p:
        return "playoffs"
    if "play-in" in p:
        return "play-in"
    if "road to msi" in p:
        return "road-to-msi"
    return "regular"


@st.cache_data
def load_games() -> pd.DataFrame:
    df = load_csv("games").copy()
    if df.empty:
        return df
    df["datetime_kst"] = _to_kst(df["datetime_utc"])
    for col in ["gamelength", "team1_kills", "team2_kills", "team1_gold", "team2_gold",
                "team1_dragons", "team2_dragons", "team1_barons", "team2_barons",
                "team1_towers", "team2_towers", "game_in_match"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in ["team1_picks", "team2_picks", "team1_bans", "team2_bans"]:
        df[col] = df[col].fillna("")
    tours = load_tournaments()[["page", "scope", "league_short", "year", "split", "stage", "name"]]
    return df.merge(tours.rename(columns={"name": "tournament"}), on="page", how="left")


@st.cache_data
def player_canon() -> dict:
    """경기 기록 속 선수 표기 → 현재 선수 페이지 (data/player_aliases.csv).

    Leaguepedia는 같은 선수가 대소문자만 다르게(Knight / knight) 적히거나 ID를 바꾼 뒤(Cry → Zet)
    옛 표기로 남아 있는 경우가 있어, 선수 리다이렉트(PlayerRedirects)로 한 사람으로 묶는다.
    """
    df = load_csv("player_aliases")
    return dict(zip(df["alias"], df["page"])) if not df.empty else {}


def canon(series: pd.Series) -> pd.Series:
    """선수 이름 열을 현재 선수 페이지 이름으로 바꾼다."""
    m = player_canon()
    return series.map(lambda n: m.get(n, n)) if m else series


@st.cache_data
def load_players(include_foreign: bool = False) -> pd.DataFrame:
    frames = [load_csv("players")]
    if include_foreign:
        frames.append(load_csv("players_foreign"))
    df = pd.concat([f for f in frames if not f.empty], ignore_index=True)
    if df.empty:
        return df
    df["player"] = canon(df["player"])
    df["datetime_kst"] = _to_kst(df["datetime_utc"])
    for col in ["kills", "deaths", "assists", "cs", "gold", "damage", "vision",
                "team_kills", "team_gold"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["win"] = df["win"].eq("Yes")
    tours = load_tournaments()[["page", "scope", "league_short", "year", "split", "stage", "name"]]
    return df.merge(tours.rename(columns={"name": "tournament"}), on="page", how="left")


@st.cache_data
def load_schedule() -> pd.DataFrame:
    df = load_csv("schedule").copy()
    if df.empty:
        return df
    df["datetime_kst"] = _to_kst(df["datetime_utc"])
    for col in ["team1_score", "team2_score", "best_of"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["winner"] = pd.to_numeric(df["winner"], errors="coerce")
    df["tab"] = df["tab"].fillna("")
    if "mvp" in df:
        df["mvp"] = df["mvp"].replace({"N/A": None, "": None})               # 'N/A' = MVP 기록 없음
        # 직접 채운 매치 MVP (import_manual.py → data/manual_mvp.csv): 기록이 없는 경기에만
        manual = load_csv("manual_mvp")
        if not manual.empty:
            pom = manual[manual["kind"] == "MVP"].drop_duplicates("match_id").set_index("match_id")["player"]
            # 'POG 선정 안함' 경기도 매치 MVP(결승 MVP)는 그대로 둔다 — 비우는 건 세트 POG뿐 (load_game_mvp)
            df["mvp"] =df["mvp"].fillna(df["match_id"].map(pom))
        df["mvp"] = canon(df["mvp"])
    tours = load_tournaments()[["page", "scope", "league_short", "year", "split", "stage", "name"]]
    return df.merge(tours.rename(columns={"name": "tournament"}), on="page", how="left")


@st.cache_data
def load_game_mvp() -> pd.DataFrame:
    """세트별 POG (match_id, game_in_match, game_id, pog). 2024년까지 LCK는 매치 MVP 대신 세트마다 POG를 뽑았다."""
    cols = ["match_id", "page", "game_in_match", "game_id", "pog", "source"]
    lp = load_csv("game_mvp").assign(source="leaguepedia")
    # Liquipedia 보충분 (collect_liquipedia.py): Leaguepedia에 기록이 없는 경기에만 쓴다
    extra = load_csv("game_mvp_liquipedia")
    if not extra.empty:
        # Leaguepedia에 세트 POG나 매치 MVP가 이미 있는 경기는 빼고 (Liquipedia 값은 사실상 매치 MVP라 중복 집계 방지)
        sched = load_csv("schedule")
        has_mvp = set(sched.loc[sched["mvp"].notna() & (sched["mvp"] != "N/A"), "match_id"]) if "mvp" in sched else set()
        extra = extra[~extra["match_id"].isin(set(lp.get("match_id", [])) | has_mvp)]
    # 직접 채운 세트 POG (import_manual.py → data/manual_mvp.csv)
    manual = load_csv("manual_mvp")
    if not manual.empty:
        # 'POG 선정 안함'으로 직접 확인한 경기: Leaguepedia·Liquipedia의 POG도 모두 뺀다
        none = set(manual.loc[manual["kind"] == "NONE", "match_id"])
        lp = lp[~lp["match_id"].isin(none)] if not lp.empty else lp
        extra = extra[~extra["match_id"].isin(none)] if not extra.empty else extra
        manual = (manual[manual["kind"] == "POG"].rename(columns={"player": "pog"})
                  .assign(source="manual")[["match_id", "game_in_match", "game_id", "pog", "source"]])
        # 직접 입력한 경기는 그 경기 전체를 입력값으로 쓴다 (Leaguepedia에 세트 POG가 일부만 있던 국제전 등)
        if not lp.empty:
            lp = lp[~lp["match_id"].isin(set(manual["match_id"]))]
        if not extra.empty:
            extra = extra[~extra["match_id"].isin(set(manual["match_id"]))]
    frames = [d for d in (lp, extra, manual) if not d.empty]
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=cols)
    df["game_in_match"] = pd.to_numeric(df["game_in_match"], errors="coerce")
    df["pog"] = canon(df["pog"])
    return df.sort_values(["match_id", "game_in_match"], kind="stable")


@st.cache_data
def load_season_mvp() -> pd.DataFrame:
    """LCK 정규 시즌 MVP (page, player). 수집분(collect.py) + 직접 입력분(data/season_mvp_manual.csv).

    공동 수상이면 한 시즌에 여러 줄이다. 직접 입력분은 수집분에 그 시즌이 없을 때만 쓴다.
    """
    got = load_csv("season_mvp")
    manual = load_csv("season_mvp_manual")
    if not manual.empty:
        manual = manual[~manual["page"].isin(set(got.get("page", [])))]
    frames = [d[["page", "player"]] for d in (got, manual) if not d.empty]
    if not frames:
        return pd.DataFrame(columns=["page", "player"])
    df = pd.concat(frames, ignore_index=True)
    df["player"] = canon(df["player"])
    return df


@st.cache_data
def match_pogs() -> dict:
    """매치 ID → 세트 순서대로의 POG 목록."""
    return load_game_mvp().groupby("match_id", sort=False)["pog"].apply(list).to_dict()


@st.cache_data
def liquipedia_matches() -> set:
    """POG를 Liquipedia에서 보충한 경기 ID (출처 표시용)."""
    gm = load_game_mvp()
    return set(gm.loc[gm["source"] == "liquipedia", "match_id"])


@st.cache_data
def load_rosters() -> pd.DataFrame:
    df = load_csv("rosters").copy()
    if df.empty:
        return df
    df["player"] = canon(df["player"])
    tours = load_tournaments()[["page", "scope", "year", "split", "stage"]]
    return df.merge(tours, on="page", how="left")


@st.cache_data
def load_teams() -> pd.DataFrame:
    return load_csv("teams")


@st.cache_data
def load_team_renames() -> pd.DataFrame:
    df = load_csv("team_renames").copy()
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
    return df


@st.cache_data
def load_champions() -> pd.DataFrame:
    return load_csv("champions")


@st.cache_data
def nickname_ko_map() -> dict:
    """data/nickname_ko.json: 닉네임(소문자) → 한글 읽기 (예: faker → 페이커)."""
    import json
    path = DATA_DIR / "nickname_ko.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k.strip().lower(): v for k, v in data.items() if not k.startswith("_")}


def nickname_ko(player: str) -> str:
    """선수의 한글 닉네임 (없으면 빈 문자열)."""
    return nickname_ko_map().get(str(player).split(" (")[0].strip().lower(), "")


@st.cache_data
def load_player_info() -> pd.DataFrame:
    """선수 프로필 (한글 본명, 영문 이름, 국적, 생년월일). index = 선수 페이지 이름."""
    df = load_csv("player_info")
    if df.empty:
        return df
    df["player"] = canon(df["player"])
    # 같은 선수의 여러 표기 중 한글 이름이 있는 행을 남긴다
    df = df.sort_values("native_name", na_position="last")
    return df.drop_duplicates("player").set_index("player")


@st.cache_data
def load_player_images() -> pd.DataFrame:
    """선수 사진 목록에 대회 연도·시작일을 붙인다 (시즌에 맞는 사진을 고르기 위해)."""
    df = load_csv("player_images").copy()
    if df.empty:
        return df
    df["player"] = canon(df["player"])
    tours = load_tournaments()[["page", "year", "date_start"]]
    df = df.merge(tours, on="page", how="left")
    # 대회 정보가 없는 사진은 파일 이름 속 연도(예: 'T1 Faker 2024 Split 2.png')로 보충
    file_year = pd.to_numeric(df["file"].str.extract(r"(20\d\d)")[0], errors="coerce")
    df["year"] = df["year"].astype("Float64").fillna(file_year)
    df["sort_date"] = pd.to_datetime(df["sort_date"], errors="coerce").fillna(df["date_start"])
    return df
