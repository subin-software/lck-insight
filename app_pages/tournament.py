"""🏆 대회 정보: 대회를 고르면 최종 순위, 우승팀, 결승과 MVP, 대회 기록 상위 선수, 메타, 단계별 결과를 보여준다."""
import pandas as pd
import streamlit as st

from utils import champions as champ
from utils.bracket import render_stage, split_stages
from utils.data_loader import has_data, liquipedia_matches, load_players, load_tournaments, match_pogs
from utils.meta import champion_table
from utils.teams import display_name, season_aliases, team_games, team_info
from utils.match_view import render_match
from utils.teams import ROLE_KO, clickable_table, player_photo, show_table, team_label, team_logo
from utils.tournaments import (INTL_ORDER, cup_group_table, event_schedule, event_season_mvps, events,
                               official_results, standings_from_series)


def player_with_team(player: str, team) -> str:
    """'Kiin (Gen.G)'처럼 선수 이름 옆에 그 대회 소속 팀을 붙인다."""
    name = display_name(player)
    return f"{name} ({team_label(team)})" if isinstance(team, str) else name


@st.dialog("경기 상세", width="large")
def show_match_dialog(match_id: str) -> None:
    render_match(match_id)


def mvp_label(mvp, match_id) -> str:
    """매치 MVP가 있으면 그 선수, 없으면 세트별 POG를 세트 순서대로 (예: 'Faker · Zeus')."""
    if isinstance(mvp, str) and mvp:
        return display_name(mvp)
    return " · ".join(display_name(p) for p in pogs.get(match_id, []))


pogs = match_pogs()
GOLD, SILVER, BRONZE = "#C89B3C", "#9CA3AF", "#B45309"
TAB_KO = {"Finals": "결승", "Semifinals": "준결승", "Quarterfinals": "8강"}
NO_FINALS_MVP = {"2012 Worlds", "2013 Worlds"}     # 결승 MVP를 뽑지 않은 대회

st.title("🏆 대회 정보")
st.caption("대회를 고르면 최종 순위와 우승팀, 결승전과 MVP, 대회 기록 상위 선수, 많이 쓰인 챔피언, "
           "단계별 경기 결과를 한 화면에서 볼 수 있습니다.")

if not has_data():
    st.warning("아직 수집된 데이터가 없습니다.")
    st.stop()

ev = events()
info = team_info()
tours_stage = load_tournaments()[["page", "stage"]]


def logo(team: str, size: int = 28) -> str:
    url = info.at[team, "logo"] if team in info.index else None
    return f"<img src='{url}' style='width:{size}px;height:{size}px;object-fit:contain'>" if url else ""


def tab_ko(tab: str) -> str:
    if tab in TAB_KO:
        return TAB_KO[tab]
    return str(tab).replace("Round ", "") + "라운드" if str(tab).startswith("Round ") else tab


def hero_card(player: str, title: str, rows: pd.DataFrame, page, year, label: str, size: int = 150,
              top_champs: bool = False) -> str:
    """MVP를 주인공처럼 보여 주는 카드: 큰 사진 + 금색 테두리 + 그 기간 기록(KDA, 세트, 챔피언).

    rows: 그 선수의 해당 기간 세트 기록, label: '결승' / '정규 시즌',
    top_champs: True면 가장 많이 쓴 챔피언 5개, False면 세트 순서대로 쓴 챔피언.
    """
    team = rows["team"].iloc[-1] if not rows.empty else None
    photo = player_photo(player, [page], int(year) if pd.notna(year) else None, team)
    if not rows.empty:
        k, d_, a = (int(rows[c].sum()) for c in ("kills", "deaths", "assists"))
        picks = list(rows["champion"].value_counts().index[:5]) if top_champs else list(rows["champion"])
        champs = " ".join(f"<img src='{champ.icon(c)}' title='{champ.name_ko(c)}' style='width:30px;height:30px;"
                          f"border-radius:6px'>" for c in picks if champ.icon(c))
        extra = f" · 승률 {rows['win'].mean():.0%}" if top_champs else ""
        stats = (f"<div style='margin-top:8px;font-size:0.95rem'>{label} KDA <b>{k}/{d_}/{a}</b>"
                 f" · {len(rows)}세트{extra}</div><div style='margin-top:6px;display:flex;gap:4px'>{champs}</div>")
    else:
        stats = ""
    img = (f"<img src='{photo}' style='width:{size}px;height:{int(size * 1.2)}px;object-fit:cover;"
           f"object-position:top;border-radius:12px;border:2px solid {GOLD}'>" if photo
           else f"<div style='font-size:{size // 2}px'>👤</div>")
    big = size >= 140
    return (f"<div style='display:flex;align-items:center;gap:22px;padding:18px 22px;border-radius:14px;"
            f"border:1px solid rgba(200,155,60,0.6);background:linear-gradient(135deg,rgba(200,155,60,0.18),"
            f"rgba(200,155,60,0.04));margin:{'14px 0 18px' if big else '6px 0 12px'};{'' if big else 'min-height:222px;box-sizing:border-box'}'>{img}"
            f"<div><div style='font-size:0.85rem;font-weight:700;color:{GOLD};letter-spacing:0.05em'>"
            f"🏅 {title}</div>"
            f"<div style='font-size:{2.4 if big else 1.9}rem;font-weight:800;line-height:1.1;margin-top:4px'>"
            f"{display_name(player)}</div>"
            f"<div style='display:flex;align-items:center;gap:6px;margin-top:6px;opacity:0.85'>"
            f"{logo(team, 22) if team else ''}<span>{team_label(team) if team else ''}</span></div>"
            f"{stats}</div></div>")


# ------------------------------------------------------------------ 선택
c1, c2, c3 = st.columns([2, 1, 2])
leagues = ["LCK Cup", "LCK", "First Stand", "MSI", "EWC", "Worlds"]   # 한 해 안에서 열리는 순서
league = c1.pills("대회 종류", leagues, default="LCK", selection_mode="single") or "LCK"
if league == "LCK Cup":
    sub = ev[ev["split"] == "LCK Cup"]
elif league == "LCK":
    sub = ev[(ev["league"] == "LCK") & (ev["split"] != "LCK Cup")]
else:
    sub = ev[ev["league"] == league]
this_year = pd.Timestamp.now(tz="Asia/Seoul").year
year_options = sorted(sub["year"].unique(), reverse=True)
# 기본값: 올해(없으면 올해 이전 가장 최근 연도). Leaguepedia에 미리 만들어진 다음 연도 대회는 '(예정)'으로 표시
past = [y for y in year_options if y <= this_year]
year = c2.selectbox("연도", year_options, index=year_options.index(past[0]) if past else 0,
                    format_func=lambda y: f"{y}년" + (" (예정)" if y > this_year else ""),
                    key=f"tour_year_{league}")
sub = sub[sub["year"] == year]
key = c3.selectbox("대회", list(sub["event_key"]), format_func=lambda k: sub.set_index("event_key").at[k, "name"],
                   disabled=len(sub) == 1)
event = sub.set_index("event_key").loc[key]
pages = tuple(event["pages"])

sched = event_schedule(pages).copy()
tg = team_games()
eg = tg[tg["page"].isin(pages)].copy()
is_lck = event["scope"] == "LCK"
is_cup = event["split"] == "LCK Cup"
if is_lck:                                   # 시즌 중 이름이 바뀐 팀은 하나로 (예: DRX → Kiwoom DRX)
    alias = season_aliases(eg)
    for col in ("team1", "team2"):
        sched[col] = sched[col].map(lambda t: alias.get(t, t))
    for col in ("team", "opponent"):
        eg[col] = eg[col].map(lambda t: alias.get(t, t))
played = sched[sched["winner"].notna()]
results = official_results(pages)

if played.empty:
    st.info("이 대회는 아직 치러진 경기가 없습니다.")
    st.stop()

# ------------------------------------------------------------------ 개요
final = played.iloc[-1]
champion = final["team1"] if final["winner"] == 1 else final["team2"]
runner_up = final["team2"] if final["winner"] == 1 else final["team1"]
prize_total = results["prize"].sum() if not results.empty else 0
teams_n = eg["team"].nunique()

st.markdown(
    f"<div style='border:1px solid rgba(128,128,128,0.2);border-top:4px solid {GOLD};border-radius:12px;"
    f"padding:16px 20px;margin:8px 0 12px'>"
    f"<div style='font-size:1.5rem;font-weight:800'>{event['name']}</div>"
    f"<div style='opacity:0.7;font-size:0.9rem;margin-top:2px'>"
    f"{event['start']:%Y.%m.%d} ~ {played['datetime_kst'].max():%Y.%m.%d} · 참가 {teams_n}팀 · "
    f"{len(played)}매치 {eg['game_id'].nunique()}세트"
    + (f" · 총상금 ${prize_total:,.0f}" if prize_total else "") + "</div>"
    f"<div style='display:flex;align-items:center;gap:10px;margin-top:12px'>{logo(champion, 48)}"
    f"<div><div style='font-size:0.8rem;opacity:0.7'>🏆 우승</div>"
    f"<div style='font-size:1.3rem;font-weight:800'>{champion}</div></div></div></div>",
    unsafe_allow_html=True)

if is_lck:
    tab_rank, tab_bracket, tab_final, tab_stats, tab_matches = st.tabs(
        ["🥇 최종 순위", "🔥 포스트시즌", "🎯 결승 · MVP", "📊 대회 기록", "📋 경기 결과"])
else:
    tab_rank, tab_bracket, tab_final, tab_stats, tab_matches = st.tabs(
        ["🥇 최종 순위", "🗺️ 스테이지", "🎯 결승 · MVP", "📊 대회 기록", "📋 경기 결과"])

# LCK 정규 시즌 순위 / LCK Cup 그룹 배틀 순위
standing, cup_table = pd.DataFrame(), pd.DataFrame()
if is_cup:
    cup_table = cup_group_table(played)
elif is_lck:
    regular_pages = set(tours_stage.loc[tours_stage["stage"] == "regular", "page"])
    standing = standings_from_series(played[played["page"].isin(regular_pages)])

# ------------------------------------------------------------------ 최종 순위
with tab_rank:
    # LCK 스플릿: 첫 화면 맨 위에 정규 시즌 MVP와 결승 MVP를 나란히
    if is_lck and not is_cup:
        season_mvp = event_season_mvps(pages)
        final_mvp = final.get("mvp") if isinstance(final.get("mvp"), str) and final.get("mvp") else None
        if season_mvp or final_mvp:
            lp_all = load_players()
            lp_all = lp_all[lp_all["page"].isin(pages)].sort_values("datetime_kst")
            reg = lp_all[lp_all["page"].isin(set(tours_stage.loc[tours_stage["stage"] == "regular", "page"]))]
            final_rows = lp_all[lp_all["game_id"].isin(eg.loc[eg["match_id"] == final["match_id"], "game_id"])]
            cards = [hero_card(p, "정규 시즌 MVP" if len(season_mvp) == 1 else "정규 시즌 공동 MVP",
                               reg[reg["player"] == p], final["page"], final.get("year"), "정규 시즌", size=110,
                               top_champs=True) for p in season_mvp]
            if final_mvp:
                cards.append(hero_card(final_mvp, "결승 MVP", final_rows[final_rows["player"] == final_mvp],
                                       final["page"], final.get("year"), "결승", size=110))
            for col, card in zip(st.columns(len(cards)), cards):
                col.markdown(card, unsafe_allow_html=True)
    if is_cup and not cup_table.empty:
        cols = st.columns(2)
        for col, grp in zip(cols, ["승자 그룹", "패자 그룹"]):
            part = cup_table[cup_table["그룹"] == grp]
            rows = "".join(
                f"<div style='display:flex;align-items:center;gap:10px;padding:6px 8px;border-radius:6px;"
                f"background:{'rgba(200,155,60,0.12)' if r['그룹 순위'] == 1 else 'transparent'}'>"
                f"<span style='width:18px;opacity:0.6'>{int(r['그룹 순위'])}</span>{logo(t, 26)}"
                f"<span style='flex:1;font-weight:700'>{t}</span>"
                f"<span>{int(r['매치승'])}승 {int(r['매치패'])}패</span>"
                f"<span style='width:40px;text-align:right;opacity:0.6;font-size:0.85rem'>{int(r['세트득실']):+d}</span></div>"
                for t, r in part.iterrows())
            total = int(part["그룹 승수"].iloc[0]) if not part.empty else 0
            col.markdown(
                f"<div style='border:1px solid rgba(128,128,128,0.22);border-radius:10px;padding:10px 12px'>"
                f"<div style='font-weight:700;border-left:3px solid {GOLD};padding-left:8px;margin-bottom:6px'>"
                f"{'🏆 ' if grp == '승자 그룹' else ''}{grp} <span style='opacity:0.6;font-weight:400'>"
                f"· 그룹 합계 {total}승</span></div>{rows}</div>", unsafe_allow_html=True)
        st.caption("그룹 배틀은 다른 그룹 팀과만 경기하며, 두 그룹 중 매치 승수 합이 많은 쪽이 승자 그룹입니다. "
                   "그룹 안 순위는 매치 승수 → 세트 득실 → 세트 승수 순입니다. "
                   "Play-in·Play-off 결과는 🔥 포스트시즌 탭에서 볼 수 있습니다.")
    elif is_lck and not standing.empty:
        medal = {1: ("🥇", GOLD), 2: ("🥈", SILVER), 3: ("🥉", BRONZE)}
        top4 = standing.head(4)
        cols = st.columns(len(top4))
        for col, (team, r) in zip(cols, top4.iterrows()):
            icon, color = medal.get(int(r["순위"]), ("🏅", BRONZE))
            col.markdown(
                f"<div style='text-align:center;border:1px solid rgba(128,128,128,0.2);border-top:3px solid {color};"
                f"border-radius:10px;padding:12px 6px'>{logo(team, 52)}"
                f"<div style='font-size:0.85rem;margin-top:6px'>{icon} 정규 시즌 {int(r['순위'])}위</div>"
                f"<div style='font-weight:800'>{team}</div>"
                f"<div style='font-size:0.8rem;opacity:0.7'>{int(r['매치승'])}승 {int(r['매치패'])}패 · 득실 {int(r['세트득실']):+d}</div>"
                f"</div>", unsafe_allow_html=True)
        table = standing.reset_index().rename(columns={"team": "팀"})
        table["세트 승률"] = table["세트승"] / (table["세트승"] + table["세트패"])
        st.markdown("**정규 시즌 순위**")
        show_table(table[["순위", "팀", "매치승", "매치패", "세트승", "세트패", "세트득실", "세트 승률"]],
                   fmt={"세트득실": "{:+d}"}, bars=("세트 승률",))
        st.caption("정규 시즌(모든 라운드) 매치 승수 → 세트 득실 순입니다. Road to MSI·플레이인·플레이오프 결과는 "
                   "🔥 포스트시즌 탭에서 볼 수 있습니다.")
    else:
        if results.empty:
            # 공식 순위가 없으면 결승 결과로 1·2위만 표시
            results = pd.DataFrame({"place": ["1", "2"], "place_number": [1, 2], "team": [champion, runner_up],
                                    "prize": [None, None]})
            st.caption("공식 최종 순위 기록이 없어 결승 결과로 1·2위만 표시합니다.")
        podium = results[results["place_number"] <= 4].drop_duplicates("team").head(4)
        cols = st.columns(len(podium)) if len(podium) else []
        medal = {1: ("🥇", GOLD), 2: ("🥈", SILVER), 3: ("🥉", BRONZE)}
        for col, r in zip(cols, podium.itertuples()):
            icon, color = medal.get(int(r.place_number), ("🏅", BRONZE))
            prize = f"${r.prize:,.0f}" if pd.notna(r.prize) else ""
            col.markdown(
                f"<div style='text-align:center;border:1px solid rgba(128,128,128,0.2);border-top:3px solid {color};"
                f"border-radius:10px;padding:12px 6px'>{logo(r.team, 52)}"
                f"<div style='font-size:0.85rem;margin-top:6px'>{icon} {r.place}위</div>"
                f"<div style='font-weight:800'>{r.team}</div>"
                f"<div style='font-size:0.8rem;opacity:0.7'>{prize}</div></div>", unsafe_allow_html=True)

        rec = eg.groupby("team").agg(세트승=("win", "sum"), 세트=("win", "size"))
        ser = sched[sched["winner"].notna()]
        match_w = pd.concat([ser.loc[ser["winner"] == 1, "team1"], ser.loc[ser["winner"] == 2, "team2"]]).value_counts()
        match_n = pd.concat([ser["team1"], ser["team2"]]).value_counts()
        full = results.drop_duplicates("team").copy()
        full["매치"] = full["team"].map(lambda t: f"{match_w.get(t, 0)}승 {match_n.get(t, 0) - match_w.get(t, 0)}패")
        full["세트 승률"] = full["team"].map(lambda t: rec.at[t, "세트승"] / rec.at[t, "세트"] if t in rec.index else None)
        full["지역"] = full["team"].map(lambda t: info.at[t, "region"] if t in info.index else "")
        st.markdown("**전체 순위**")
        show_table(full[["place", "team", "지역", "매치", "세트 승률", "prize"]]
                   .rename(columns={"place": "순위", "team": "팀", "prize": "상금"}),
                   bars=("세트 승률",), fmt={"상금": "${:,.0f}"})
        st.caption("순위·상금은 Leaguepedia 공식 대회 결과 기준입니다 (공동 순위는 '5-8'처럼 표시).")

# ------------------------------------------------------------------ 단계별 대진표 (LCK 포스트시즌 / 국제 대회 스테이지)
def short_name(t: str) -> str:
    return info.at[t, "short"] if t in info.index and isinstance(info.at[t, "short"], str) else display_name(t)


def logo_url(t: str):
    return info.at[t, "logo"] if t in info.index else None


with tab_bracket:
    if is_lck:
        # LCK: 정규 시즌 뒤 단계를 페이지(Road to MSI / 플레이인 / 플레이오프) 단위로 나눈다
        stage_names = {"road-to-msi": "Road to MSI", "play-in": "Play-in", "playoffs": "Play-off"}
        stage_of = dict(zip(tours_stage["page"], tours_stage["stage"]))
        stages = {}
        if is_cup:
            tabs = sched["tab"].astype(str)
            stages["Play-in"] = sched[tabs.str.startswith("Play-In")]
            stages["Play-off"] = sched[tabs.str.startswith("Playoffs") | (tabs == "Finals")]
            cup_rank = {t: f"{r['그룹'][:2]} {int(r['그룹 순위'])}위" for t, r in cup_table.iterrows()}
            seed = lambda t: cup_rank.get(t, "")  # noqa: E731
        else:
            for p in pages:
                if stage_of.get(p) in stage_names:
                    stages[stage_names[stage_of[p]]] = sched[sched["page"] == p]
            rank = {t: int(r["순위"]) for t, r in standing.iterrows()} if not standing.empty else {}
            seed = lambda t: f"정규 {rank[t]}위" if t in rank else ""  # noqa: E731
        empty_msg = "이 대회에는 Road to MSI·Play-in·Play-off 단계가 따로 없습니다."
        note = "팀 이름 아래는 그룹 배틀 순위입니다." if is_cup else "팀 이름 아래는 정규 시즌 순위입니다."
    else:
        # 국제 대회: 그 해 실제 포맷의 단계로 나눈다 (예: 2026 Worlds = Play-in / Swiss / Knock-out)
        stages = split_stages(sched, event["league"], int(event["year"]))
        seed = lambda t: info.at[t, "region"] if t in info.index and isinstance(info.at[t, "region"], str) else ""  # noqa: E731
        empty_msg = "이 대회의 단계별 경기 기록이 없습니다."
        note = "팀 이름 아래는 소속 지역(스위스 스테이지는 그 경기 전 전적)입니다."
    order = [n for n in stages if not stages[n].empty]
    if not order:
        st.info(empty_msg)
    else:
        pick = st.pills("단계", order, default=order[-1], selection_mode="single",
                        key=f"bracket_stage_{key}") or order[-1]
        html = render_stage(stages[pick], pick, short_name, logo_url, seed, f"{event['name']} {pick}")
        st.markdown(html, unsafe_allow_html=True)
        st.caption(f"금색으로 표시된 쪽이 이긴 팀입니다. {note} 승자조·패자조는 '그 경기 전에 이미 진 적이 "
                   "있는지'로, 조별 리그의 조는 '서로 경기한 팀끼리'로 구분했습니다.")

# ------------------------------------------------------------------ 결승 · MVP
with tab_final:
    s1, s2 = int(final["team1_score"]), int(final["team2_score"])
    w1 = final["winner"] == 1
    mvp = final.get("mvp")
    st.markdown(
        f"<div style='display:flex;align-items:center;justify-content:center;gap:24px;padding:16px;"
        f"border:1px solid rgba(128,128,128,0.2);border-radius:12px'>"
        f"<div style='text-align:center;opacity:{1 if w1 else 0.55}'>{logo(final['team1'], 56)}"
        f"<div style='font-weight:700'>{final['team1']}</div></div>"
        f"<div style='font-size:2.4rem;font-weight:800'><span style='color:{GOLD if w1 else SILVER}'>{s1}</span>"
        f"<span style='opacity:0.4'> : </span><span style='color:{GOLD if not w1 else SILVER}'>{s2}</span></div>"
        f"<div style='text-align:center;opacity:{1 if not w1 else 0.55}'>{logo(final['team2'], 56)}"
        f"<div style='font-weight:700'>{final['team2']}</div></div></div>"
        f"<div style='text-align:center;opacity:0.7;font-size:0.85rem;margin-top:6px'>"
        f"{final['datetime_kst']:%Y.%m.%d %H:%M} (한국 시간) · {tab_ko(final['tab'])}</div>",
        unsafe_allow_html=True)
    final_pogs = pogs.get(final["match_id"], [])
    fp = load_players()
    fp = fp[fp["game_id"].isin(eg.loc[eg["match_id"] == final["match_id"], "game_id"])]

    def mvp_card(player: str, title: str, big: bool = True) -> str:
        return hero_card(player, title, fp[fp["player"] == player], final["page"], final.get("year"), "결승",
                         size=150 if big else 96)

    if isinstance(mvp, str) and mvp:
        st.markdown(mvp_card(mvp, "결승 MVP"), unsafe_allow_html=True)
    elif final_pogs:
        # 세트마다 POG를 뽑던 시기: 결승에서 POG를 가장 많이 받은 선수를 크게, 세트별 POG는 아래에 작게
        top_pog = pd.Series(final_pogs).value_counts()
        st.markdown(mvp_card(top_pog.index[0], f"결승 최다 POG ({top_pog.iloc[0]}회)"), unsafe_allow_html=True)
        st.markdown("<div style='margin-top:8px;font-size:0.9rem;opacity:0.85'>결승 세트별 POG: " + " · ".join(
            f"{i}세트 <b>{display_name(p)}</b>" for i, p in enumerate(final_pogs, 1)) + "</div>",
            unsafe_allow_html=True)
    elif event["name"] in NO_FINALS_MVP:
        st.info("이 대회는 결승 MVP를 따로 선정하지 않았습니다.")
    # 매치 MVP와 세트 POG를 따로 센다. 둘 다 있는 대회는 합계로 순위를 매기고 두 숫자를 함께 보여 준다
    pog_s = pd.Series([p for m in played["match_id"] for p in pogs.get(m, [])], dtype=str)
    mvp_s = played["mvp"].dropna() if "mvp" in played else pd.Series(dtype=str)
    counts = pd.DataFrame({"MVP": mvp_s.value_counts(), "POG": pog_s.value_counts()}).fillna(0).astype(int)
    if not counts.empty:
        if not mvp_s.empty and not pog_s.empty:
            counts["합계"] = counts["MVP"] + counts["POG"]
            sort_by, cols = ["합계", "MVP"], ["MVP", "POG", "합계"]
            title, note = "MVP·POG 순위", "(매치 MVP + 세트 POG 합계 기준)"
        elif not pog_s.empty:
            sort_by, cols, title, note = ["POG"], ["POG"], "POG 횟수 순위", "(세트마다 선정된 POG 기준)"
        else:
            sort_by, cols, title, note = ["MVP"], ["MVP"], "MVP 횟수 순위", "(매치마다 선정된 MVP 기준)"
        # 이 대회에서 뛴 팀 (MVP 이름은 대소문자가 다르게 적히기도 해서 소문자로도 찾는다)
        tp = load_players()
        tp = tp[tp["page"].isin(pages)].sort_values("datetime_kst")
        team_of = tp.groupby("player")["team"].last()
        team_of_lower = {k.lower(): v for k, v in team_of.items()}
        top = counts.sort_values(sort_by, ascending=False).head(10).rename_axis("mvp").reset_index()
        top["_team"] = top["mvp"].map(lambda m: team_of.get(m, team_of_lower.get(str(m).lower())))
        top["선수"] = top.apply(lambda r: player_with_team(r["mvp"], r["_team"]), axis=1)
        top["_logo"] = top["_team"].map(team_logo)
        top.insert(0, "순위", top[sort_by[0]].rank(method="min", ascending=False).astype(int))
        st.markdown(f"**이 대회 {title}** {note}")
        show_table(top[["순위", "선수", "_logo"] + cols].rename(columns={"MVP": "MVP 횟수", "POG": "POG 횟수"}),
                   icons={"선수": "_logo"})
        if set(played["match_id"]) & liquipedia_matches():
            st.caption("이 대회의 POG 기록 일부는 [Liquipedia](https://liquipedia.net/leagueoflegends/) "
                       "(CC BY-SA 3.0)에서 보충했습니다.")
    else:
        st.caption("이 대회는 Leaguepedia에 경기 MVP·세트 POG 기록이 없습니다.")

# ------------------------------------------------------------------ 대회 기록
with tab_stats:
    p = load_players()
    p = p[p["page"].isin(pages)]
    min_games = max(3, int(p.groupby("player").size().median() // 2)) if not p.empty else 3
    agg = p.groupby("player").agg(팀=("team", "last"), 포지션=("role", lambda s: s.mode().iat[0]),
                                  경기=("game_id", "nunique"), 킬=("kills", "sum"), 데스=("deaths", "sum"),
                                  어시=("assists", "sum"), 승=("win", "sum"))
    agg = agg[agg["경기"] >= min_games]
    agg["KDA"] = (agg["킬"] + agg["어시"]) / agg["데스"].clip(lower=1)
    agg.index = agg.index.map(display_name)
    a, b = st.columns(2)
    agg["선수"] = [player_with_team(n, t) for n, t in zip(agg.index, agg["팀"])]
    agg["_logo"] = agg["팀"].map(team_logo)
    agg["포지션"] = agg["포지션"].map(lambda r: ROLE_KO.get(r, r))
    with a:
        st.markdown(f"**KDA 상위 선수** ({min_games}경기 이상)")
        show_table(agg.sort_values("KDA", ascending=False).head(10)[["선수", "_logo", "포지션", "경기", "KDA"]],
                   icons={"선수": "_logo"}, fmt={"KDA": "{:.2f}"})
    with b:
        st.markdown("**최다 킬 선수**")
        show_table(agg.sort_values("킬", ascending=False).head(10)[["선수", "_logo", "포지션", "경기", "킬"]],
                   icons={"선수": "_logo"})

    ct = champion_table(eg)
    if not ct.empty:
        ct = ct.head(10).assign(아이콘=lambda d: d.index.map(champ.icon), 이름=lambda d: d.index.map(champ.name_ko))
        st.markdown("**가장 많이 등장한 챔피언** (픽 + 밴)")
        st.dataframe(ct[["아이콘", "이름", "픽", "밴", "등장률", "승률"]], hide_index=True, width="stretch",
                     column_config={"아이콘": st.column_config.ImageColumn(width="small"),
                                    "픽": st.column_config.NumberColumn(format="%d"),
                                    "밴": st.column_config.NumberColumn(format="%d"),
                                    "등장률": st.column_config.ProgressColumn(format="percent", min_value=0,
                                                                           max_value=1),
                                    "승률": st.column_config.NumberColumn(format="percent")})

# ------------------------------------------------------------------ 경기 결과
with tab_matches:
    stages = list(dict.fromkeys(played["tab"].fillna("")))[::-1]
    stage = st.selectbox("단계", ["전체"] + stages, format_func=lambda t: t if t == "전체" else tab_ko(t))
    view = played if stage == "전체" else played[played["tab"] == stage]
    rows = view.sort_values("datetime_kst", ascending=False).assign(
        날짜=lambda d: d["datetime_kst"].dt.strftime("%m.%d %H:%M"),
        단계=lambda d: d["tab"].map(tab_ko),
        스코어=lambda d: d["team1_score"].astype(int).astype(str) + " : " + d["team2_score"].astype(int).astype(str),
        MVP=lambda d: d.apply(lambda r: mvp_label(r.get("mvp"), r["match_id"]), axis=1))
    # 승리 팀은 스코어로 알 수 있으므로 따로 열을 두지 않고 이름을 굵게 표시한다
    # 행을 누르면 경기 일정 페이지와 같은 경기 상세 화면을 창으로 띄운다
    clicked = clickable_table(
        rows.rename(columns={"team1": "팀 1", "team2": "팀 2"})[["날짜", "단계", "팀 1", "스코어", "팀 2", "MVP"]],
        row_ids=rows["match_id"].tolist(), key=f"results_{key}_{stage}",
        strong=lambda r, c: rows.at[r.name, "winner"] == {"팀 1": 1, "팀 2": 2}.get(c), max_height=440)
    if clicked:
        show_match_dialog(clicked)
    lp_used = bool(set(rows["match_id"]) & liquipedia_matches())
    st.caption("행을 누르면 세트별 픽·밴과 선수 기록을 볼 수 있습니다. 굵게 표시된 팀이 승리 팀입니다. MVP 칸에 이름이 여러 개면 세트별 POG(세트마다 선정, 2024년까지의 "
               "LCK 등)를 세트 순서대로 적은 것입니다. 빈칸은 공개된 기록이 없는 경기입니다."
               + (" 일부 POG 출처: [Liquipedia](https://liquipedia.net/leagueoflegends/) (CC BY-SA 3.0)."
                  if lp_used else ""))
