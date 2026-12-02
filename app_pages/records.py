"""🏅 역대 기록실: 한 경기 선수 기록, 경기 기록(최장·최단·킬), 통산 기록, 팀 최다 연승."""
import numpy as np
import pandas as pd
import streamlit as st

from utils import champions as champ
from utils.data_loader import has_data, load_game_mvp, load_games, load_schedule
from utils.match_view import render_match
from utils.players import player_games
from utils.teams import ROLE_KO, clickable_table, display_name, show_table, team_series

st.title("🏅 역대 기록실")
st.caption("2011년 롤드컵부터 지금까지 수집한 LCK·국제전 기록에서 한 경기 최고 기록, 가장 길었던 경기, "
           "통산 기록, 팀 최다 연승을 찾아봅니다. 표의 행을 누르면 그 경기의 상세 기록이 열립니다. "
           "LCK 경기는 2016년부터, 국제전은 2011년부터 수집되어 있습니다.")

if not has_data():
    st.warning("아직 수집된 데이터가 없습니다.")
    st.stop()

SCOPES = {"LCK + 국제전": ["LCK", "INTL"], "LCK": ["LCK"], "국제전": ["INTL"]}


@st.dialog("경기 상세", width="large")
def show_match_dialog(match_id: str) -> None:
    render_match(match_id)


@st.cache_data
def player_rows() -> pd.DataFrame:
    p = player_games(include_foreign=False)
    p = p[p["scope"].isin(["LCK", "INTL"])]
    return p.merge(load_games()[["game_id", "match_id"]], on="game_id", how="left")


@st.cache_data
def pog_mvp_rows() -> pd.DataFrame:
    """선수별 POG(세트)·MVP(매치) 수상 기록 한 줄씩 (match_id, player, kind)."""
    gm = load_game_mvp()[["match_id", "pog"]].rename(columns={"pog": "player"}).assign(kind="POG")
    sc = load_schedule()
    mv = sc.loc[sc["mvp"].notna(), ["match_id", "mvp"]].rename(columns={"mvp": "player"}).assign(kind="MVP")
    out = pd.concat([gm, mv], ignore_index=True)
    return out.merge(sc[["match_id", "scope", "year"]], on="match_id", how="left")


pr = player_rows()
games = load_games()
games = games[games["scope"].isin(["LCK", "INTL"])]

f1, f2 = st.columns([1, 2])
scope_name = f1.radio("범위", list(SCOPES), horizontal=True, key="rec_scope")
years = sorted(pr["year"].dropna().astype(int).unique())
y0, y1 = f2.select_slider("기간", options=years, value=(years[0], years[-1]), key="rec_years")
scopes = SCOPES[scope_name]


def in_range(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["scope"].isin(scopes) & df["year"].between(y0, y1)]


P, G = in_range(pr), in_range(games)
DATE = "%Y.%m.%d"

tab_game, tab_match, tab_career, tab_streak = st.tabs(
    ["🎯 한 경기 선수 기록", "⏱️ 경기 기록", "📚 통산 기록", "🔥 팀 최다 연승"])

# ------------------------------------------------------------------ 한 경기 선수 기록
with tab_game:
    GAME_RECORDS = {
        "최다 킬": ("kills", False, "{:.0f}킬"),
        "최다 어시스트": ("assists", False, "{:.0f}어시스트"),
        "최다 CS": ("cs", False, "{:.0f}"),
        "최다 딜량": ("damage", False, "{:,.0f}"),
        "분당 딜량": ("dpm", False, "{:,.0f}"),
        "노데스 최다 킬+어시스트": ("ka_nodeath", False, "{:.0f}"),
    }
    rec = st.segmented_control("기록", list(GAME_RECORDS), default="최다 킬", key="rec_game")
    rec = rec or "최다 킬"
    col, _, f = GAME_RECORDS[rec]
    df = P.assign(ka_nodeath=np.where(P["deaths"] == 0, P["kills"] + P["assists"], np.nan))
    if col == "dpm":
        df = df[df["gamelength"] >= 15]                   # 아주 짧은 경기(서렌 등)는 분당 기록에서 뺀다
    top = df.dropna(subset=[col]).sort_values([col, "datetime_kst"], ascending=[False, True]).head(15)
    if top.empty:
        st.info("이 범위에는 기록이 없습니다.")
    else:
        table = pd.DataFrame({
            "순위": top[col].rank(method="min", ascending=False).astype(int).values,
            "선수": top["player"].map(display_name).values,
            "팀": top["team"].values,
            "포지션": top["role"].map(ROLE_KO).values,
            "아이콘": top["champion"].map(champ.icon).values,
            "챔피언": top["champion"].map(champ.name_ko).values,
            "K/D/A": top[["kills", "deaths", "assists"]].astype("Int64").astype(str).agg("/".join, axis=1).values,
            rec: [f.format(v) for v in top[col]],
            "상대": top["team_vs"].values,
            "대회": top["tournament"].values,
            "날짜": top["datetime_kst"].dt.strftime(DATE).values,
        })
        clicked = clickable_table(table, row_ids=top["match_id"].fillna("").tolist(), key=f"rec_game_{rec}",
                                  icons={"챔피언": "아이콘"}, highlight=lambda r: r["순위"] == 1)
        if clicked:
            show_match_dialog(clicked)
        notes = {"최다 딜량": "딜량은 2020년 이후 기록만 있습니다.",
                 "분당 딜량": "딜량은 2020년 이후 기록만 있고, 15분 미만 경기는 뺐습니다.",
                 "노데스 최다 킬+어시스트": "한 번도 죽지 않은 경기 중 킬+어시스트가 가장 많은 경기입니다."}
        st.caption(notes.get(rec, "같은 기록이면 먼저 나온 경기가 위에 있습니다."))

# ------------------------------------------------------------------ 경기 기록
def fmt_len(v: float) -> str:
    sec = round(v * 60)
    return f"{sec // 60}분 {sec % 60:02d}초"


with tab_match:
    g = G.assign(total_kills=G["team1_kills"] + G["team2_kills"],
                 kill_gap=(G["team1_kills"] - G["team2_kills"]).abs(),
                 gold_gap=(G["team1_gold"] - G["team2_gold"]).abs())
    MATCH_RECORDS = {
        "최장 경기": ("gamelength", False, fmt_len),
        "최단 경기": ("gamelength", True, fmt_len),
        "양 팀 합산 최다 킬": ("total_kills", False, lambda v: f"{v:.0f}킬"),
        "양 팀 합산 최소 킬": ("total_kills", True, lambda v: f"{v:.0f}킬"),
        "최대 골드 차이": ("gold_gap", False, lambda v: f"{v:,.0f}"),
    }
    rec = st.segmented_control("기록", list(MATCH_RECORDS), default="최장 경기", key="rec_match") or "최장 경기"
    col, asc, f = MATCH_RECORDS[rec]
    top = g.dropna(subset=[col]).sort_values([col, "datetime_kst"], ascending=[asc, True]).head(15)
    if top.empty:
        st.info("이 범위에는 기록이 없습니다.")
    else:
        table = pd.DataFrame({
            "순위": top[col].rank(method="min", ascending=asc).astype(int).values,
            "팀 1": top["team1"].values,
            "킬": (top["team1_kills"].astype("Int64").astype(str) + " : "
                  + top["team2_kills"].astype("Int64").astype(str)).values,
            "팀 2": top["team2"].values,
            rec: [f(v) for v in top[col]],
            "경기 시간": [f"{int(v)}분" if pd.notna(v) else "-" for v in top["gamelength"]],
            "대회": top["tournament"].values,
            "날짜": top["datetime_kst"].dt.strftime(DATE).values,
        })
        if col == "gamelength":
            table = table.drop(columns="경기 시간")
        win = top["win_team"].values
        clicked = clickable_table(table, row_ids=top["match_id"].tolist(), key=f"rec_match_{rec}",
                                  strong=lambda r, c: table.at[r.name, c] == win[r.name] if c in ("팀 1", "팀 2")
                                  else False,
                                  highlight=lambda r: r["순위"] == 1)
        if clicked:
            show_match_dialog(clicked)
        st.caption("굵게 표시된 팀이 그 세트의 승리 팀입니다. 골드 차이는 경기가 끝났을 때 두 팀 골드의 차이입니다.")

# ------------------------------------------------------------------ 통산 기록
with tab_career:
    awards = pog_mvp_rows()
    awards = awards[awards["scope"].isin(scopes) & awards["year"].between(y0, y1)]
    agg = P.groupby("player").agg(경기=("game_id", "size"), 승리=("win", "sum"), 킬=("kills", "sum"),
                                  데스=("deaths", "sum"), 어시스트=("assists", "sum"),
                                  챔피언=("champion", "nunique"), 포지션=("role", lambda s: s.mode().iat[0]))
    last_team = P.sort_values("datetime_kst").groupby("player")["team"].last()
    agg["최근 팀"] = last_team
    agg["KDA"] = (agg["킬"] + agg["어시스트"]) / agg["데스"].clip(lower=1)
    agg["승률"] = agg["승리"] / agg["경기"]
    cnt = awards.groupby(["player", "kind"]).size().unstack(fill_value=0)
    agg["POG"] = cnt["POG"] if "POG" in cnt else 0
    agg["MVP"] = cnt["MVP"] if "MVP" in cnt else 0
    agg[["POG", "MVP"]] = agg[["POG", "MVP"]].fillna(0).astype(int)
    agg["POG+MVP"] = agg["POG"] + agg["MVP"]

    min_games = 200 if scope_name != "국제전" else 50
    CAREER = {"최다 경기": "경기", "최다 승리": "승리", "최다 킬": "킬", "최다 어시스트": "어시스트",
              "최다 POG·MVP": "POG+MVP", "최다 챔피언 수": "챔피언",
              f"최고 KDA ({min_games}경기 이상)": "KDA", f"최고 승률 ({min_games}경기 이상)": "승률"}
    rec = st.segmented_control("기록", list(CAREER), default="최다 경기", key="rec_career") or "최다 경기"
    col = CAREER[rec]
    base = agg[agg["경기"] >= min_games] if col in ("KDA", "승률") else agg
    top = base.sort_values([col, "경기"], ascending=False).head(15).reset_index()
    top.insert(0, "순위", top[col].rank(method="min", ascending=False).astype(int))
    top["선수"] = top["player"].map(display_name)
    top["포지션"] = top["포지션"].map(ROLE_KO)
    top = top.rename(columns={"최근 팀": "팀"})
    show_cols = ["순위", "선수", "포지션", "팀", col] + [c for c in ["경기", "승률", "KDA"] if c != col]
    if col == "POG+MVP":
        show_cols = ["순위", "선수", "포지션", "팀", "POG+MVP", "POG", "MVP", "경기"]
    show_table(top[show_cols], fmt={"KDA": "{:.2f}", "승률": "{:.0%}"},
               highlight=lambda r: r["순위"] == 1)
    st.caption("팀은 그 선수의 가장 최근 소속입니다. POG는 세트별 Player of the Game(2024년까지 LCK 등), "
               "MVP는 매치 MVP입니다. 공개된 기록이 없는 경기(LCK 2016 서머·2017 스프링, 일부 국제전)는 빠져 있어 "
               "실제보다 적을 수 있습니다.")

# ------------------------------------------------------------------ 팀 최다 연승
with tab_streak:
    st.caption("매치(시리즈) 단위 연승입니다. 같은 범위·기간의 경기만 이어서 셉니다 "
               "(예: 'LCK'를 고르면 LCK 경기끼리만 이어 셈). 해외 팀과 2016년 이전 LCK 팀은 국제전 경기만 이어서 셉니다.")
    ser = team_series()
    ser = ser[ser["scope"].isin(scopes) & ser["year"].between(y0, y1)].sort_values("datetime_kst")
    latest = ser["datetime_kst"].max()
    runs = []
    for team, s in ser.groupby("team"):
        s = s.reset_index(drop=True)
        run_id = (~s["win"]).cumsum()
        for _, r in s[s["win"]].groupby(run_id[s["win"]]):
            nxt = s.index.max() >= r.index.max() + 1
            ended = s.loc[r.index.max() + 1] if nxt else None
            runs.append({"팀": team, "연승": len(r),
                         "시작": r["datetime_kst"].iloc[0].strftime(DATE),
                         "끝": r["datetime_kst"].iloc[-1].strftime(DATE),
                         "연승을 끊은 팀": ended["opponent"] if ended is not None else (
                             "진행 중" if latest - r["datetime_kst"].iloc[-1] < pd.Timedelta(days=150) else "-"),
                         "대회": " → ".join(dict.fromkeys(r["tournament"].dropna()))})
    if not runs:
        st.info("이 범위에는 기록이 없습니다.")
    else:
        top = pd.DataFrame(runs).sort_values(["연승", "시작"], ascending=[False, True]).head(15)
        top.insert(0, "순위", top["연승"].rank(method="min", ascending=False).astype(int))
        top["대회"] = top["대회"].str.slice(0, 60)
        show_table(top, team_cols=("팀", "연승을 끊은 팀"), highlight=lambda r: r["연승을 끊은 팀"] == "진행 중")
        st.caption("금색 행은 아직 이어지고 있는 연승입니다. 팀 이름은 그 경기 당시의 이름입니다.")
