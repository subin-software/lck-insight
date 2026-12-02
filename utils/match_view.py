"""경기 상세 화면 (경기 일정·대회 정보 페이지에서 함께 쓴다): 스코어, 세트별 픽·밴·POG, 선수 기록, 예정 경기 미리보기."""
import pandas as pd
import streamlit as st

from utils import champions as champ
from utils.data_loader import load_game_mvp, load_games, load_players, load_schedule
from utils.teams import display_name, lineage_of, show_table, team_info, team_series

LEAGUE_COLOR = {"LCK": "#C89B3C", "Worlds": "#2563EB", "MSI": "#7C3AED",
                "First Stand": "#0891B2", "EWC": "#16A34A"}
TAB_KO = {"Finals": "결승", "Semifinals": "준결승", "Quarterfinals": "8강"}
GOLD = "#C89B3C"


def short(team: str) -> str:
    info = team_info()
    if team in info.index and isinstance(info.at[team, "short"], str):
        return info.at[team, "short"]
    return display_name(team)        # 'LYON (2024 American Team)' → 'LYON'


def logo(team: str) -> str | None:
    info = team_info()
    return info.at[team, "logo"] if team in info.index else None


def tab_ko(tab: str) -> str:
    if tab in TAB_KO:
        return TAB_KO[tab]
    return tab.replace("Round ", "") + "라운드" if str(tab).startswith("Round ") else tab


def render_match(match_id: str) -> None:
    """경기 하나의 상세 화면을 그린다."""
    sched = load_schedule()
    if match_id not in set(sched["match_id"]):
        st.info("경기 정보를 찾지 못했습니다.")
        return
    match = sched[sched["match_id"] == match_id].iloc[0]
    played = pd.notna(match["winner"])
    color = LEAGUE_COLOR.get(match["league_short"], "#6B7280")


    def team_block(team: str, won: bool | None, align: str) -> str:
        img = f"<img src='{logo(team)}' style='width:56px;height:56px;object-fit:contain'>" if logo(team) else ""
        weight, opacity = ("800", "1") if won in (True, None) else ("500", "0.55")
        return (f"<div style='flex:1;display:flex;flex-direction:column;align-items:{align};gap:6px;opacity:{opacity}'>"
                f"{img}<span style='font-size:1.05rem;font-weight:{weight}'>{display_name(team)}</span></div>")


    if played:
        s1, s2 = int(match["team1_score"]), int(match["team2_score"])
        w1 = match["winner"] == 1
        score_html = (f"<span style='color:{GOLD if w1 else '#9CA3AF'}'>{s1}</span>"
                      f"<span style='opacity:0.4;margin:0 10px'>:</span>"
                      f"<span style='color:{GOLD if not w1 else '#9CA3AF'}'>{s2}</span>")
    else:
        w1 = None
        score_html = f"<span style='opacity:0.6;font-size:1.4rem'>{match['datetime_kst']:%H:%M}</span>"
    bo = int(match["best_of"]) if pd.notna(match["best_of"]) else None
    weekday = "월화수목금토일"[match["datetime_kst"].weekday()]
    chips = [f"{match['datetime_kst']:%Y.%m.%d} ({weekday}) {match['datetime_kst']:%H:%M}",
             match["tournament"], tab_ko(match["tab"])]
    if bo:
        chips.append(f"{bo}판 {bo // 2 + 1}선승")
    _gm = load_game_mvp()
    set_pog = {int(r.game_in_match): r.pog for r in _gm[_gm["match_id"] == match_id].itertuples()
               if pd.notna(r.game_in_match)}
    # 스코어 바로 아래: 매치 MVP (세트 POG는 각 세트 카드에 표시)
    mine_pog = _gm[_gm["match_id"] == match_id]
    if isinstance(match.get("mvp"), str) and match["mvp"]:
        mvp_line = f"🏅 MVP <b>{display_name(match['mvp'])}</b>"
    elif not mine_pog.empty and mine_pog["game_in_match"].isna().all():
        # 세트 번호를 모르는 보충 기록은 세트 카드에 못 붙이므로 여기에 경기 단위로 보여 준다
        mvp_line = "🏅 POG " + " · ".join(f"<b>{display_name(p)}</b>" for p in mine_pog["pog"])
    else:
        mvp_line = ""
    mvp_html = (f"<div style='text-align:center;margin-top:10px;font-size:1.05rem;color:{GOLD}'>{mvp_line}</div>"
                if mvp_line else "")
    chip_html = "".join(f"<span style='font-size:0.75rem;padding:2px 8px;border-radius:999px;"
                        f"background:rgba(128,128,128,0.12);margin:0 3px'>{c}</span>" for c in chips)
    st.markdown(
        f"<div style='border:1px solid rgba(128,128,128,0.2);border-top:4px solid {color};border-radius:12px;"
        f"padding:18px 20px;margin:12px 0'>"
        f"<div style='display:flex;align-items:center;justify-content:space-between'>"
        f"{team_block(match['team1'], None if w1 is None else w1, 'center')}"
        f"<div style='font-size:2.4rem;font-weight:800;min-width:140px;text-align:center'>{score_html}</div>"
        f"{team_block(match['team2'], None if w1 is None else not w1, 'center')}</div>"
        f"{mvp_html}<div style='text-align:center;margin-top:12px'>{chip_html}</div></div>",
        unsafe_allow_html=True)

    games = load_games()
    sets = games[games["match_id"] == match_id].sort_values("game_in_match")


    def icons(picks: str, size: int = 30, faded: bool = False) -> str:
        out = []
        for name in [c.strip() for c in str(picks).split(",") if c.strip() and c.strip() != "None"]:
            url, alt = champ.icon(name), champ.name_ko(name)
            style = f"width:{size}px;height:{size}px;border-radius:6px;margin-right:3px;" + \
                ("filter:grayscale(80%);opacity:0.6" if faded else "")
            out.append(f"<img src='{url}' title='{alt}' style='{style}'>" if url else f"<span title='{alt}'>{alt}</span>")
        return "".join(out)


    if played and not sets.empty:
        players = load_players()
        for g in sets.itertuples():
            win1 = g.win_team == g.team1
            rows = ""
            for team, picks, bans, kills, won, side_color in [
                    (g.team1, g.team1_picks, g.team1_bans, g.team1_kills, win1, "#3B82F6"),
                    (g.team2, g.team2_picks, g.team2_bans, g.team2_kills, not win1, "#EF4444")]:
                badge = (f"<span style='font-size:0.7rem;font-weight:700;color:#fff;background:{GOLD};"
                         f"padding:1px 7px;border-radius:999px;margin-left:6px'>WIN</span>" if won else "")
                rows += (f"<div style='display:flex;align-items:center;gap:12px;padding:8px 10px;border-radius:8px;"
                         f"background:{'rgba(200,155,60,0.08)' if won else 'transparent'}'>"
                         f"<div style='width:150px;display:flex;align-items:center;gap:6px'>"
                         f"<span style='width:8px;height:8px;border-radius:50%;background:{side_color}'></span>"
                         f"<b>{short(team)}</b>{badge}</div>"
                         f"<div style='width:52px;font-size:0.85rem;opacity:0.8'>"
                         f"{int(kills) if pd.notna(kills) else '-'}킬</div>"
                         f"<div style='flex:1'>{icons(picks)}</div>"
                         f"<div style='opacity:0.9'>{icons(bans, 20, faded=True)}</div></div>")
            n_set = int(g.game_in_match)
            pog_html = (f"<span style='margin-left:8px;color:#C89B3C;font-weight:600'>🏅 POG "
                        f"{display_name(set_pog[n_set])}</span>" if n_set in set_pog else "")
            st.markdown(
                f"<div style='border:1px solid rgba(128,128,128,0.2);border-radius:10px;padding:10px 12px 8px;"
                f"margin-top:10px'><div style='display:flex;justify-content:space-between;font-size:0.85rem;"
                f"margin:0 4px 6px'><span><b>{n_set}세트</b>{pog_html}</span><span style='opacity:0.6'>"
                f"{g.gamelength:.0f}분 · 패치 {g.patch} · 🔵 블루 / 🔴 레드 · 오른쪽 흐린 아이콘은 밴</span></div>"
                f"{rows}</div>", unsafe_allow_html=True)
            with st.expander(f"{int(g.game_in_match)}세트 선수 기록"):
                ps = players[players["game_id"] == g.game_id].copy()
                ps["아이콘"] = ps["champion"].map(champ.icon)
                ps["선수"] = ps["player"].map(display_name)
                ps["챔피언"] = ps["champion"].map(champ.name_ko)
                ps["K/D/A"] = ps[["kills", "deaths", "assists"]].astype("Int64").astype(str).agg("/".join, axis=1)
                show_table(ps[["team", "role", "선수", "아이콘", "챔피언", "K/D/A", "cs", "gold", "damage"]]
                           .rename(columns={"team": "팀", "role": "포지션", "cs": "CS", "gold": "골드", "damage": "딜량"}),
                           icons={"챔피언": "아이콘"}, fmt={"골드": "{:,.0f}", "딜량": "{:,.0f}"})
    elif played:
        st.info("이 경기의 세트별 기록은 수집되지 않았습니다.")
    else:
        # 예정 경기 미리보기: 상대 전적, 최근 흐름, 예상 승률
        ser = team_series()
        a_names, b_names = lineage_of(match["team1"]), lineage_of(match["team2"])
        h2h = ser[ser["team"].isin(a_names) & ser["opponent"].isin(b_names)]
        from utils.model import predict, series_prob
        p, _ = predict(match["team1"], match["team2"], a_blue=True)
        p = (p + 1 - predict(match["team2"], match["team1"], a_blue=True)[0]) / 2   # 진영 미정 → 양쪽 평균
        c = st.columns(4)
        c[0].metric(f"{short(match['team1'])} 예상 승률", f"{(series_prob(p, bo) if bo and bo > 1 else p):.0%}",
                    f"세트 {p:.0%}" if bo and bo > 1 else None, delta_color="off", delta_arrow="off", border=True)
        c[1].metric("상대 전적", f"{int(h2h['win'].sum())}승 {int((~h2h['win']).sum())}패", border=True)
        for col, names, team in [(c[2], a_names, match["team1"]), (c[3], b_names, match["team2"])]:
            recent10 = ser[ser["team"].isin(names)].tail(10)
            col.metric(f"{short(team)} 최근 10매치", f"{int(recent10['win'].sum())}승 {int((~recent10['win']).sum())}패",
                       border=True)
        st.caption("예상 승률은 승부 예측 페이지의 모델로 계산했습니다 (진영 미정이라 양쪽 진영의 평균).")
