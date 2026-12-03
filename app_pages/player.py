"""👤 선수 분석: 커리어 추이, 챔피언 폭, 선수 비교(레이더 + 라인 맞대결), 팀원, 플레이 유형 군집(KMeans)."""
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from utils import champions as champ
from utils.data_loader import has_data, load_player_info, nickname_ko
from utils.tournaments import HONORS, finals_mvps, season_mvps, team_year_summary
from utils.players import (ARCHETYPES, MIN_GAMES, ROLE_METRICS, STYLE_FEATURES, UNAVAILABLE, metric_defs,
                           lane_matchups, period_values, player_games, position_percentiles, position_table, role_percentiles,
                           teammates, year_ranges,
                           season_table, similar_players, style_clusters, summarize)
from utils.teams import ROLE_KO, ROLE_ORDER, display_name, player_photo, team_label, team_logo
from utils.teams import clickable_table, show_table

SCOPE_KO = {"LCK": "LCK", "INTL": "국제전", "FOREIGN": "해외 리그"}
SCOPE_COLOR = {"LCK": "#C89B3C", "국제전": "#3B82F6", "해외 리그": "#10B981"}
STYLE_COLOR = {"캐리형": "#EF4444", "팀플레이형": "#3B82F6", "안정형": "#10B981",
               "공격형": "#F59E0B", "조력형": "#8B5CF6"}

st.title("👤 선수 분석")
st.caption("선수를 고르면 커리어 기록(LCK·국제전·해외 리그), 챔피언 폭, 다른 선수와의 비교, "
           "머신러닝(KMeans)으로 분류한 플레이 유형을 보여줍니다.")

if not has_data():
    st.warning("아직 수집된 데이터가 없습니다.")
    st.stop()

pg = player_games(include_foreign=True)

# ------------------------------------------------------------------ 선수 선택
@st.cache_data
def player_index() -> pd.DataFrame:
    """선수 목록: 주 포지션, 마지막 팀, LCK·국제전 경기 수 (많이 뛴 순)."""
    main = pg[pg["scope"].isin(["LCK", "INTL"])].sort_values("datetime_kst")
    idx = main.groupby("player").agg(games=("game_id", "size"), role=("role", lambda s: s.mode().iat[0]),
                                     team=("team", "last"), last=("datetime_kst", "max"))
    return idx.sort_values("games", ascending=False)


idx = player_index()
c1, c2 = st.columns([1, 3])
# 팀 분석 로스터에서 넘어온 경우: 그 선수를 미리 선택해 둔다
if "player_pick" in st.session_state:
    st.session_state["player_role"] = "전체"
    st.session_state["player_select"] = st.session_state.pop("player_pick")

role_filter = c1.selectbox("포지션", ["전체"] + list(ROLE_ORDER), format_func=lambda r: ROLE_KO.get(r, r),
                           key="player_role")
options = idx if role_filter == "전체" else idx[idx["role"] == role_filter]
if st.session_state.get("player_select") not in options.index:
    st.session_state["player_select"] = None
_native = load_player_info()


def _player_label(p: str) -> str:
    kr = _native.at[p, "native_name"] if not _native.empty and p in _native.index else None
    kr = f" ({kr})" if isinstance(kr, str) and kr else ""
    nick = nickname_ko(p)                                  # 한글 닉네임으로도 검색되게 (예: 페이커)
    return (f"{display_name(p)}{' · ' + nick if nick else ''}{kr} · {ROLE_KO.get(idx.at[p, 'role'], idx.at[p, 'role'])} · "
            f"{team_label(idx.at[p, 'team'])} ({idx.at[p, 'games']}경기)")


player = c2.selectbox(
    "선수 (닉네임·한글 닉네임·본명으로 검색할 수 있습니다)", list(options.index), key="player_select",
    placeholder="선수를 선택하거나 이름을 입력하세요", format_func=_player_label)

if player is None:
    st.info("👆 **선수**를 선택하면 커리어, 챔피언, 선수 비교, 플레이 유형 분석이 나타납니다. "
            "포지션을 먼저 고르면 목록을 좁힐 수 있습니다.")
    st.stop()

mine = pg[pg["player"] == player].sort_values("datetime_kst")
role = idx.at[player, "role"]
total = summarize(mine)

# ------------------------------------------------------------------ 헤더
h1, h2 = st.columns([1, 4])
last = mine.iloc[-1]
photo = player_photo(player, [last["page"]], int(last["year"]), last["team"])
with h1:
    if photo:
        st.image(photo, width="stretch")
    else:
        st.markdown("<div style='font-size:96px;text-align:center'>👤</div>", unsafe_allow_html=True)
with h2:
    pinfo = load_player_info()
    prof = pinfo.loc[player] if not pinfo.empty and player in pinfo.index else None
    native = prof["native_name"] if prof is not None and isinstance(prof["native_name"], str) else ""
    st.markdown(f"## {display_name(player)}" + (f" <span style='font-size:1.3rem;opacity:0.7'>{native}</span>"
                                                 if native else ""), unsafe_allow_html=True)
    years = mine["year"].dropna().astype(int)
    extra = []
    if prof is not None:
        if isinstance(prof["name"], str):
            extra.append(prof["name"])
        if isinstance(prof["country"], str):
            extra.append(prof["country"])
        birth = pd.to_datetime(prof["birthdate"], errors="coerce")
        if pd.notna(birth):
            today = pd.Timestamp.today()
            age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
            extra.append(f"{birth:%Y.%m.%d}생 (만 {age}세)")
    st.caption(" · ".join(extra + [f"{ROLE_KO.get(role, role)}", f"최근 소속 {last['team']}",
                                   f"{years.min()}~{years.max()}년 활동", f"기록된 전체 경기 {total['games']}경기"]))

m = st.columns(4)
note = dict(delta_color="off", delta_arrow="off", border=True)
m[0].metric("통산 승률", f"{total['win_rate']:.0%}", f"{total['wins']}승 {total['games'] - total['wins']}패", **note)
m[1].metric("통산 KDA", f"{total['kda']:.2f}", border=True)
m[2].metric("킬 관여율", f"{total['kp']:.0%}", border=True)
m[3].metric("국제전 경기", f"{int((mine['scope'] == 'INTL').sum())}", border=True)

tab_career, tab_position, tab_champ, tab_compare, tab_mates, tab_style = st.tabs(
    ["📈 커리어", "🎯 포지션 지표", "🏆 챔피언", "⚔️ 선수 비교", "🤝 팀원", "🧬 플레이 유형"])


def go_player(who: str) -> None:
    """다른 선수의 선수 분석 화면으로 이동 (맨 위 선수 선택을 바꾼다)."""
    st.session_state["player_pick"] = who
    st.rerun()

# ------------------------------------------------------------------ 커리어
with tab_career:
    yearly_photos = []
    for y, df in mine.groupby("year"):
        url = player_photo(player, list(df["page"].unique()), int(y), df["team"].mode().iat[0])
        if url and url not in [u for u, _ in yearly_photos]:
            yearly_photos.append((url, f"<b>{int(y)}</b><br>{df['team'].mode().iat[0]}"))
    if yearly_photos:
        st.markdown("**연도별 프로필 사진**")
        # 원본 사진마다 비율이 달라서, 같은 크기 틀에 맞춰 잘라(object-fit: cover) 보여준다
        cards = "".join(
            f"<div style='width:96px;text-align:center'>"
            f"<img src='{url}' style='width:96px;height:120px;object-fit:cover;object-position:top;"
            f"border-radius:8px;border:1px solid rgba(128,128,128,0.25)'>"
            f"<div style='font-size:0.75rem;line-height:1.2;margin-top:4px;opacity:0.8'>{cap}</div></div>"
            for url, cap in yearly_photos)
        st.markdown(f"<div style='display:flex;flex-wrap:wrap;gap:10px'>{cards}</div>", unsafe_allow_html=True)

    # 대회 단위로 묶기: LCK는 스플릿(Spring/Summer, LCK Cup/LCK)별, 국제전·해외 리그는 대회별
    def comp_label(r) -> str:
        if r["scope"] == "LCK":
            sp = str(r["split"]) if pd.notna(r["split"]) else ""
            return sp if sp.startswith("LCK") else f"LCK {sp}".strip()
        return r["league_short"]

    mine_c = mine.assign(대회=mine.apply(comp_label, axis=1))
    rows = []
    for (y, comp, team), df in mine_c.groupby(["year", "대회", "team"]):
        s = summarize(df)
        scope = df["scope"].iloc[0]
        result = dict(team_year_summary(team, int(y))[1]).get(comp, "-") if scope in ("LCK", "INTL") else "-"
        rows.append({"_first": df["datetime_kst"].min(), "연도": int(y), "대회": comp, "로고": team_logo(team),
                     "팀": team_label(team), "최종 순위": result, "경기": s["games"], "승률": s["win_rate"],
                     "KDA": s["kda"], "킬 관여율": s["kp"], "분당 CS": s["cs_min"], "분당 딜량": s["dpm"],
                     "_team": team})
    career = pd.DataFrame(rows).sort_values("_first")

    # ---- 수상·경력 (우승 / 준우승 / 파이널 MVP / 명예의 전당)
    wins = career[career["최종 순위"] == "우승"]
    seconds = career[career["최종 순위"] == "준우승"]
    finals_mvp = finals_mvps(player)
    season_mvp = season_mvps(player)
    honors = HONORS.get(player, [])
    if len(wins) or len(seconds) or finals_mvp or season_mvp or honors:
        def honor_line(icon: str, title: str, items: list[str]) -> str:
            chips = "".join(f"<span style='display:inline-block;padding:2px 9px;margin:2px;border-radius:999px;"
                            f"border:1px solid rgba(128,128,128,0.25);font-size:0.8rem'>{x}</span>" for x in items)
            return (f"<div style='display:flex;gap:10px;align-items:flex-start;padding:6px 0'>"
                    f"<div style='min-width:120px;font-weight:700'>{icon} {title}</div><div>{chips}</div></div>")

        lines = ""
        if honors:
            lines += honor_line("🌟", "명예의 전당", honors)
        if len(wins):
            lines += honor_line("🏆", f"우승 {len(wins)}회", [f"{r.연도} {r.대회}" for r in wins.itertuples()])
        if len(seconds):
            lines += honor_line("🥈", f"준우승 {len(seconds)}회", [f"{r.연도} {r.대회}" for r in seconds.itertuples()])
        if finals_mvp:
            lines += honor_line("🏅", f"파이널 MVP {len(finals_mvp)}회", finals_mvp)
        if season_mvp:
            lines += honor_line("⭐", f"정규 시즌 MVP {len(season_mvp)}회", season_mvp)
        st.markdown("**수상 · 경력**")
        st.markdown(f"<div style='border:1px solid rgba(200,155,60,0.45);border-radius:10px;padding:8px 14px;"
                    f"background:rgba(200,155,60,0.06);margin-bottom:10px'>{lines}</div>", unsafe_allow_html=True)
        st.caption("우승·준우승은 LCK(스플릿)·LCK Cup·First Stand·MSI·EWC·Worlds 기준입니다. "
                   "파이널 MVP는 결승 MVP 기록(Leaguepedia + 직접 조사)이 있는 대회, 정규 시즌 MVP는 LCK 스플릿 기준입니다.")

    st.markdown("**시즌별 기록**")
    medal = {"우승": "🏆 ", "준우승": "🥈 ", "3위": "🥉 "}
    career["최종 순위"] = career["최종 순위"].map(lambda r: medal.get(r, "") + r)
    st.dataframe(career.drop(columns=["_first", "_team"]).iloc[::-1], hide_index=True, width="stretch", column_config={
        "로고": st.column_config.ImageColumn(width="small"),
        "연도": st.column_config.NumberColumn(format="%d"),
        "승률": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
        "KDA": st.column_config.NumberColumn(format="%.2f"),
        "킬 관여율": st.column_config.NumberColumn(format="percent"),
        "분당 CS": st.column_config.NumberColumn(format="%.1f"),
        "분당 딜량": st.column_config.NumberColumn(format="%.0f"),
    })
    st.caption("최종 순위는 그 대회에서 팀이 거둔 최종 성적입니다 (해외 리그는 '-'). 해외 리그 기록은 경기 시간이 "
               "수집되지 않아 분당 지표가 비어 있습니다. 딜량은 2020년 이후 기록만 있습니다.")

    trend = mine.assign(구분=mine["scope"].map(SCOPE_KO)).groupby(["year", "구분"]).apply(
        lambda d: pd.Series({"KDA": summarize(d)["kda"], "승률": d["win"].mean(), "경기": len(d)}),
        include_groups=False).reset_index()
    left, right = st.columns(2)
    for col, metric, fmt in [(left, "KDA", None), (right, "승률", ".0%")]:
        fig = px.line(trend, x="year", y=metric, color="구분", markers=True, hover_data=["경기"],
                      color_discrete_map=SCOPE_COLOR)
        fig.update_layout(height=300, margin=dict(t=30, b=10), xaxis_title=None, legend_title=None,
                          title=dict(text=f"연도별 {metric}", font_size=14))
        fig.update_xaxes(dtick=1)
        if fmt:
            fig.update_yaxes(tickformat=fmt, range=[0, 1])
        col.plotly_chart(fig, width="stretch")

# ------------------------------------------------------------------ 포지션 지표
with tab_position:
    seasons_pos = position_table()
    own_pos = seasons_pos[(seasons_pos["player"] == player)].sort_values("year")
    if own_pos.empty:
        st.info(f"이 선수는 LCK에서 한 시즌 {MIN_GAMES}경기 이상 뛴 기록이 없어 포지션 지표를 계산하지 않습니다.")
    else:
        p1, p2 = st.columns([1, 3])
        pos_year = p1.selectbox("시즌", own_pos["year"].tolist()[::-1], format_func=lambda y: f"{y}년",
                                key=f"pos_year_{player}")
        pos_role = own_pos.loc[own_pos["year"] == pos_year, "role"].iloc[0]
        p2.markdown(f"**{ROLE_KO.get(pos_role, pos_role)}** — {ROLE_METRICS[pos_role]['desc']}")

        table = position_percentiles(player, pos_year, pos_role)
        shown = table[table["값"].notna()]
        pending = table[table["값"].isna() & (table["출처"] == "oe")]
        missing = table[table["값"].isna() & (table["출처"] == "base")]

        def card(r) -> str:
            pct = r["백분위"]
            color = "#10B981" if pct >= 70 else ("#C89B3C" if pct >= 40 else "#EF4444")
            top = f"상위 {100 - pct:.0f}%" if pct >= 50 else f"하위 {pct:.0f}%"
            return (f"<div style='border:1px solid rgba(128,128,128,0.22);border-radius:10px;padding:10px 12px'>"
                    f"<div style='font-size:0.75rem;opacity:0.7'>{r['지표']}</div>"
                    f"<div style='font-size:1.35rem;font-weight:800'>{r['형식'].format(r['값'])}</div>"
                    f"<div style='height:6px;background:rgba(128,128,128,0.18);border-radius:3px;margin:6px 0 4px'>"
                    f"<div style='width:{pct:.0f}%;height:6px;background:{color};border-radius:3px'></div></div>"
                    f"<div style='font-size:0.72rem;opacity:0.75'>{top} · 평균 {r['형식'].format(r['포지션 평균'])}"
                    f"</div></div>")

        cards_col, radar_col = st.columns([3, 2])
        with cards_col:
            for title, part in [("공통 지표", shown[shown["공통"]]),
                                (f"{ROLE_KO.get(pos_role)} 핵심 지표", shown[~shown["공통"]])]:
                if part.empty:
                    continue
                st.markdown(f"**{title}**")
                st.markdown("<div style='display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));"
                            "gap:8px'>" + "".join(card(r) for _, r in part.iterrows()) + "</div>",
                            unsafe_allow_html=True)
        with radar_col:
            radar = shown.dropna(subset=["백분위"])
            if len(radar) >= 3:
                labels = radar["지표"].tolist()
                fig = go.Figure()
                fig.add_trace(go.Scatterpolar(r=[50] * (len(labels) + 1), theta=labels + labels[:1],
                                              name="포지션 중간값", line=dict(color="#9CA3AF", dash="dot"),
                                              hoverinfo="skip"))
                fig.add_trace(go.Scatterpolar(
                    r=radar["백분위"].tolist() + radar["백분위"].tolist()[:1], theta=labels + labels[:1],
                    fill="toself", name=f"{display_name(player)} ({pos_year})", line_color="#C89B3C",
                    opacity=0.75, hovertemplate="%{theta}: 백분위 %{r:.0f}<extra></extra>"))
                fig.update_layout(polar=dict(radialaxis=dict(range=[0, 100], tickvals=[25, 50, 75],
                                                             tickfont_size=9)),
                                  height=400, margin=dict(t=40, b=20, l=95, r=95),
                                  title=dict(text="지표별 백분위", font_size=14),
                                  legend=dict(orientation="h", y=-0.08, x=0.5, xanchor="center"))
                st.plotly_chart(fig, width="stretch", key=f"pos_radar_{player}_{pos_year}")
        st.caption(f"백분위: {pos_year}년 LCK {ROLE_KO.get(pos_role)} 선수(한 시즌 {MIN_GAMES}경기 이상) 사이에서의 위치입니다. "
                   "데스처럼 낮을수록 좋은 지표는 낮을수록 높은 백분위가 됩니다.")

        notes = []
        if not pending.empty:
            notes.append("**15분 지표 등 준비 중**: " + ", ".join(pending["지표"]) +
                         " — Oracle's Elixir 경기 데이터가 필요한 지표로, 데이터를 추가하면 자동으로 표시됩니다.")
        if not missing.empty:
            notes.append("**이 시즌 기록 없음**: " + ", ".join(missing["지표"]) +
                         " (딜량은 2020년, 시야 점수는 2019년부터 기록됨)")
        if pos_role in UNAVAILABLE:
            notes.append(f"**공개 데이터에 없는 지표**: {UNAVAILABLE[pos_role]}")
        for n in notes:
            st.caption(n)

        role_keys = [r for r in table.itertuples() if not r.공통 and r.출처 == "base"]
        if role_keys and len(own_pos) > 1:
            st.markdown("**시즌별 변화**")
            pick = st.selectbox("지표", [r.key for r in role_keys], key=f"pos_metric_{player}",
                                format_func=lambda k: table.set_index("key").at[k, "지표"])
            fmt = table.set_index("key").at[pick, "형식"]
            pool_avg = seasons_pos[seasons_pos["role"] == pos_role].groupby("year")[pick].mean()
            trend = pd.DataFrame({"연도": own_pos["year"], display_name(player): own_pos[pick].values})
            trend["포지션 평균"] = trend["연도"].map(pool_avg)
            long = trend.melt("연도", var_name="구분", value_name="값").dropna()
            fig = px.line(long, x="연도", y="값", color="구분", markers=True,
                          color_discrete_sequence=["#C89B3C", "#9CA3AF"])
            fig.update_layout(height=320, margin=dict(t=10, b=10), legend_title=None, yaxis_title=None,
                              yaxis_tickformat=".0%" if "%" in fmt else None)
            fig.update_xaxes(dtick=1)
            st.plotly_chart(fig, width="stretch")

# ------------------------------------------------------------------ 챔피언
with tab_champ:
    y_min, y_max = int(years.min()), int(years.max())
    period = (st.slider("기간", y_min, y_max, (y_min, y_max)) if y_min < y_max else (y_min, y_max))
    sel = mine[mine["year"].between(*period)]
    pool = sel.groupby("champion").apply(lambda d: pd.Series(summarize(d)), include_groups=False)
    pool = pool.sort_values("games", ascending=False).reset_index()
    a, b, c = st.columns(3)
    a.metric("사용한 챔피언 수", f"{len(pool)}개", border=True)
    b.metric("가장 많이 쓴 챔피언", champ.name_ko(pool.iloc[0]["champion"]) if len(pool) else "-", border=True)
    top3 = pool.head(3)["games"].sum() / max(pool["games"].sum(), 1)
    c.metric("상위 3개 챔피언 비중", f"{top3:.0%}", border=True,
             help="낮을수록 다양한 챔피언을 고르게 사용했다는 뜻입니다.")
    table = pool.head(20).assign(아이콘=lambda d: d["champion"].map(champ.icon),
                                 이름=lambda d: d["champion"].map(champ.name_ko))
    st.dataframe(table[["아이콘", "이름", "games", "win_rate", "kda", "kp"]]
                 .rename(columns={"games": "경기", "win_rate": "승률", "kda": "KDA", "kp": "킬 관여율"}),
                 hide_index=True, width="stretch", column_config={
                     "아이콘": st.column_config.ImageColumn(width="small"),
                     "승률": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                     "KDA": st.column_config.NumberColumn(format="%.2f"),
                     "킬 관여율": st.column_config.NumberColumn(format="percent")})

# ------------------------------------------------------------------ 선수 비교
with tab_compare:
    st.caption("두 선수의 LCK 시즌 기록을 같은 포지션 선수들 사이의 **백분위**(0~100)로 바꿔 비교합니다. "
               f"한 시즌 {MIN_GAMES}경기 이상 뛴 선수-시즌이 비교 기준입니다.")
    seasons = season_table()

    def pick(label: str, who: str, key: str):
        own = seasons[seasons["player"] == who]
        yrs = ["LCK 커리어 전체"] + sorted(own["year"].tolist(), reverse=True)
        return st.selectbox(label, yrs, key=f"{key}_{who}", format_func=lambda y: y if isinstance(y, str) else f"{y}년")

    def values_for(who: str, period) -> tuple[dict, str]:
        lck = pg[(pg["player"] == who) & (pg["scope"] == "LCK")]
        if not isinstance(period, str):
            lck = lck[lck["year"] == period]
        r = lck["role"].mode().iat[0] if not lck.empty else role
        return period_values(who, period, r), r

    left, right = st.columns(2)
    with left:
        st.markdown(f"**A: {display_name(player)}**")
        period_a = pick("A 기간", player, "pa")
    with right:
        same_role = idx[(idx["role"] == role) & (idx.index != player)]
        other = st.selectbox("B 선수", list(same_role.index) + [p for p in idx.index if p not in same_role.index
                                                                and p != player],
                             index=None, placeholder="비교할 선수를 선택하세요",
                             format_func=display_name, key=f"pb_{player}")
        period_b = pick("B 기간", other, "pbp") if other else None

    va, ra = values_for(player, period_a)
    vb, rb = values_for(other, period_b) if other else ({"games": 0}, role)
    if other is None:
        st.info("👆 **B 선수**를 선택하면 두 선수를 비교한 레이더 차트와 지표가 나타납니다.")
    elif va["games"] == 0 or vb["games"] == 0:
        st.info("선택한 기간에 LCK 기록이 없습니다.")
    else:
        # A 선수 포지션의 지표 세트(공통 + 포지션 핵심)로 비교, 백분위는 각자 자기 포지션 기준
        defs = metric_defs(ra)
        pa, pb = role_percentiles(va, ra), role_percentiles(vb, rb)
        keys = [d[0] for d in defs if not (np.isnan(pa.get(d[0], np.nan)) or np.isnan(pb.get(d[0], np.nan)))]
        names_by_key = {d[0]: d[1] for d in defs}
        labels = [names_by_key[k] for k in keys]
        fig = go.Figure()
        for name, pct, color in [(f"{display_name(player)} ({period_a})", pa, "#C89B3C"),
                                 (f"{display_name(other)} ({period_b})", pb, "#3B82F6")]:
            fig.add_trace(go.Scatterpolar(r=[pct[k] for k in keys] + [pct[keys[0]]], theta=labels + [labels[0]],
                                          fill="toself", name=name, line_color=color, opacity=0.6))
        fig.update_layout(polar=dict(radialaxis=dict(range=[0, 100], ticksuffix="")), height=450,
                          margin=dict(t=30, b=30), legend=dict(orientation="h", y=-0.1))
        st.plotly_chart(fig, width="stretch")
        st.caption(f"**{ROLE_KO.get(ra)} 지표**로 비교합니다. " + (
            f"두 선수의 포지션이 달라({ROLE_KO.get(ra)} / {ROLE_KO.get(rb)}) B 선수는 자기 포지션 기준 백분위입니다. "
            if ra != rb else "") + "백분위는 같은 포지션 LCK 선수-시즌 전체 중 위치이며, 데스처럼 낮을수록 좋은 "
            "지표는 낮을수록 높게 표시됩니다.")

        def fmt_val(f, v):
            return f.format(v) if pd.notna(v) else "-"

        b_name = display_name(other) + (" (B)" if display_name(other) == display_name(player) else "")
        rows = [{"지표": "경기", display_name(player): f"{va['games']}", b_name: f"{vb['games']}", "우세": ""}]
        for key, label, f, higher, desc, source in defs:
            a_v, b_v = va.get(key, np.nan), vb.get(key, np.nan)
            better = ""
            if pd.notna(a_v) and pd.notna(b_v) and a_v != b_v:
                better = display_name(player) if (a_v > b_v) == higher else b_name
            rows.append({"지표": label, display_name(player): fmt_val(f, a_v), b_name: fmt_val(f, b_v),
                         "우세": better})
        comp = pd.DataFrame(rows)
        comp = comp[~((comp[display_name(player)] == "-") & (comp[b_name] == "-"))]
        st.dataframe(comp, hide_index=True, width="stretch")
        st.caption("딜량은 2020년, 시야 점수는 2019년 이후 기록만 있어 그 전 시즌은 '-'로 표시됩니다. "
                   "15분 지표는 Oracle's Elixir 데이터가 추가되면 함께 비교됩니다.")

    # ---------------- 라인 맞대결: 같은 포지션으로 직접 맞붙은 세트만
    if other is not None:
        st.divider()
        an, bn = display_name(player), display_name(other) + (" (B)" if display_name(other) == display_name(player)
                                                               else "")
        st.markdown(f"#### 🆚 라인 맞대결 · {an} vs {bn}")
        h2h = lane_matchups(pg, player, other)
        if h2h.empty:
            st.info(f"두 선수가 같은 포지션으로 맞붙은 경기 기록이 없습니다. "
                    f"(LCK·국제전·해외 리그 기록 기준)")
        else:
            st.caption("두 선수가 **같은 포지션으로 서로 다른 팀에서 직접 맞붙은 세트**만 모았습니다 "
                       "(선택한 기간과 관계없이 전체 기록). 위의 평균 비교가 '누가 전반적으로 더 잘하나'라면, "
                       "이 기록은 '실제로 붙으면 누가 이기나'입니다.")
            n, wa = len(h2h), int(h2h["win_a"].sum())

            def team_kda(s):
                return (h2h[f"kills{s}"].sum() + h2h[f"assists{s}"].sum()) / max(h2h[f"deaths{s}"].sum(), 1)

            def avg_gap(col):
                d = (h2h[f"{col}_a"] - h2h[f"{col}_b"]).dropna()
                return d.mean() if len(d) else np.nan

            mc = st.columns(4)
            mc[0].metric("맞대결 세트 전적", f"{wa}승 {n - wa}패", f"{an} 기준 · 승률 {wa / n:.0%}",
                         delta_color="off", delta_arrow="off", border=True)
            mc[1].metric("맞대결 KDA", f"{team_kda('_a'):.2f} : {team_kda('_b'):.2f}", f"{an} : {bn}",
                         delta_color="off", delta_arrow="off", border=True)
            for col_box, key, label, f in [(mc[2], "cs", "평균 CS 차이", "{:+.1f}"),
                                           (mc[3], "gold", "평균 골드 차이", "{:+,.0f}")]:
                gap = avg_gap(key)
                col_box.metric(label, f.format(gap) if pd.notna(gap) else "-",
                               f"{an} − {bn} (경기 종료 시점)", delta_color="off", delta_arrow="off", border=True)

            g1, g2 = st.columns([3, 2])
            with g1:
                yearly = (h2h.assign(승자=np.where(h2h["win_a"], an, bn))
                          .groupby(["year", "승자"]).size().reset_index(name="세트"))
                fig = px.bar(yearly, x="year", y="세트", color="승자", barmode="group",
                             color_discrete_map={an: "#C89B3C", bn: "#3B82F6"},
                             title="연도별 맞대결 승리 세트")
                fig.update_layout(height=320, margin=dict(t=50, b=10), xaxis_title=None, legend_title=None,
                                  xaxis=dict(dtick=1))
                st.plotly_chart(fig, width="stretch")
            with g2:
                mu = (h2h.groupby(["champion_a", "champion_b"])
                      .agg(세트=("win_a", "size"), 승=("win_a", "sum")).reset_index()
                      .sort_values(["세트", "승"], ascending=False).head(8))
                mu = mu.assign(아이콘A=mu["champion_a"].map(champ.icon), 아이콘B=mu["champion_b"].map(champ.icon),
                               **{f"{an} 챔피언": mu["champion_a"].map(champ.name_ko),
                                  f"{bn} 챔피언": mu["champion_b"].map(champ.name_ko),
                                  f"{an} 전적": mu["승"].astype(int).astype(str) + "승 "
                                  + (mu["세트"] - mu["승"]).astype(int).astype(str) + "패"})
                st.markdown("**자주 나온 챔피언 매치업**")
                show_table(mu[["아이콘A", f"{an} 챔피언", "아이콘B", f"{bn} 챔피언", f"{an} 전적"]],
                           icons={f"{an} 챔피언": "아이콘A", f"{bn} 챔피언": "아이콘B"})

            with st.expander(f"맞대결 세트 전체 보기 ({n}세트)"):
                def kda_txt(r, s):
                    vals = [r[f"kills{s}"], r[f"deaths{s}"], r[f"assists{s}"]]
                    return "/".join("-" if pd.isna(v) else str(int(v)) for v in vals)

                log = h2h.iloc[::-1]
                log = pd.DataFrame({
                    "날짜": log["datetime_kst"].dt.strftime("%Y.%m.%d"),
                    "대회": log["tournament"].fillna(""),
                    "아이콘A": log["champion_a"].map(champ.icon),
                    f"{an} 챔피언": log["champion_a"].map(champ.name_ko),
                    f"{an} K/D/A": [kda_txt(r, "_a") for _, r in log.iterrows()],
                    "아이콘B": log["champion_b"].map(champ.icon),
                    f"{bn} 챔피언": log["champion_b"].map(champ.name_ko),
                    f"{bn} K/D/A": [kda_txt(r, "_b") for _, r in log.iterrows()],
                    "승자": np.where(log["win_a"], an, bn),
                })
                show_table(log, icons={f"{an} 챔피언": "아이콘A", f"{bn} 챔피언": "아이콘B"}, max_height=420,
                           highlight=lambda r: r["승자"] == an)
                st.caption(f"금색 행은 {an} 선수가 이긴 세트입니다.")
            st.caption("CS·골드 차이는 라인전(15분)이 아니라 경기가 끝났을 때의 기록 차이입니다.")

# ------------------------------------------------------------------ 팀원
with tab_mates:
    mates, together = teammates(pg, player)
    if mates.empty:
        st.info("LCK·국제전에서 함께 뛴 팀원 기록이 없습니다.")
    else:
        me = display_name(player)
        st.caption(f"{me} 선수와 **같은 세트에 같은 팀으로 뛴 선수**들입니다 (LCK는 2016년, 국제전은 2011년 이후 기록). "
                   "카드의 버튼이나 표의 행을 누르면 그 선수의 선수 분석 화면으로 이동합니다.")

        def period(r) -> str:
            return year_ranges(r["years"])          # 예: 2017~2019, 2024, 2026

        def combo_text(r) -> str:
            mine_c, mate_c = r["top_combo"]
            return f"{champ.name_ko(mine_c)} + {champ.name_ko(mate_c)} ({int(r['top_combo_n'])}회)"

        # 포지션별로 가장 오래(많은 세트) 함께한 팀원
        st.markdown("#### 포지션별 가장 오래 함께한 팀원")
        best = [(r, mates[mates["role"] == r].iloc[0]) for r in ROLE_ORDER
                if r != role and (mates["role"] == r).any()]
        cols = st.columns(max(len(best), 1))
        for col, (r, m) in zip(cols, best):
            who = m.name
            photo = player_photo(who, [m["last_page"]], int(m["last_year"]) if pd.notna(m["last_year"]) else None,
                                 m["team"])
            img = (f"<img src='{photo}' style='width:84px;height:84px;object-fit:cover;object-position:top;"
                   f"border-radius:50%;border:2px solid #C89B3C'>" if photo else
                   "<div style='font-size:56px;line-height:84px'>👤</div>")
            logo = team_logo(m["team"])
            logo_html = (f"<img src='{logo}' style='width:18px;height:18px;object-fit:contain;"
                         f"vertical-align:middle;margin-right:4px'>" if logo else "")
            with col:
                st.markdown(
                    f"<div style='border:1px solid rgba(128,128,128,0.2);border-radius:12px;padding:14px 10px;"
                    f"text-align:center'>"
                    f"<div style='font-size:0.75rem;opacity:0.6;margin-bottom:6px'>{ROLE_KO.get(r, r)}</div>{img}"
                    f"<div style='font-weight:800;font-size:1.1rem;margin-top:6px'>{display_name(who)}</div>"
                    f"<div style='font-size:0.8rem;opacity:0.8'>{logo_html}{team_label(m['team'])}</div>"
                    f"<div style='margin-top:8px;font-size:0.9rem'><b>{int(m['games'])}</b>세트 · 승률 "
                    f"<b>{m['win_rate']:.0%}</b></div>"
                    f"<div style='font-size:0.75rem;opacity:0.6'>{period(m).replace('~', '&#126;')}</div></div>",
                    unsafe_allow_html=True)
                if st.button("선수 정보 보기", key=f"mate_btn_{player}_{r}", width="stretch"):
                    go_player(who)

        # 전체 팀원 표 (행을 누르면 그 선수로 이동)
        st.markdown("#### 함께 뛴 팀원 전체")
        min_g = st.select_slider("최소 함께한 세트 수", options=[1, 5, 10, 20, 50], value=5,
                                 key=f"mate_min_{player}")
        shown = mates[mates["games"] >= min_g]
        st.caption(f"{len(shown)}명 (전체 {len(mates)}명) · 함께한 세트가 많은 순")
        table = pd.DataFrame({
            "선수": [display_name(p) for p in shown.index],
            "포지션": shown["role"].map(ROLE_KO).values,
            "팀": shown["team"].values,
            "함께한 세트": shown["games"].values,
            "승률": shown["win_rate"].values,
            "함께한 시즌": [period(r) for _, r in shown.iterrows()],
            "가장 많이 함께 고른 조합 (나 + 팀원)": [combo_text(r) for _, r in shown.iterrows()],
        })
        clicked = clickable_table(table, row_ids=list(shown.index), key=f"mates_{player}_{min_g}",
                                  bars=("승률",), max_height=460)
        if clicked:
            go_player(clicked)
        st.caption("팀은 마지막으로 함께 뛴 팀입니다. 승률은 함께 뛴 세트의 승률입니다.")

        # 한 팀원과의 챔피언 조합 자세히
        st.markdown("#### 팀원과의 챔피언 조합")
        mate = st.selectbox("팀원", list(mates.index), key=f"mate_pick_{player}",
                            format_func=lambda p: f"{display_name(p)} · {ROLE_KO.get(mates.at[p, 'role'], '')} · "
                                                  f"{int(mates.at[p, 'games'])}세트")
        mrow = mates.loc[mate]
        g = together[together["player"] == mate]
        c = st.columns(4)
        c[0].metric("함께한 세트", f"{int(mrow['games'])}", border=True)
        gap = (mrow["win_rate"] - total["win_rate"]) * 100
        c[1].metric("함께한 승률", f"{mrow['win_rate']:.0%}",
                    f"{gap:+.0f}%p (내 통산 대비)" if round(gap) != 0 else "내 통산 승률과 같음",
                    delta_color="normal" if round(gap) != 0 else "off",
                    delta_arrow="auto" if round(gap) != 0 else "off", border=True)
        c[2].metric("함께한 시즌", f"{len(mrow['years'])}개 시즌", period(mrow).replace("~", r"\~"),   # '~'가 취소선이 되지 않게
                    delta_color="off", delta_arrow="off", border=True)
        # 함께한 팀: 한 줄에 한 팀씩 (로고 + 이름, 함께한 순서대로)
        team_lines = "".join(
            f"<div style='display:flex;align-items:center;gap:6px;margin-top:4px;font-size:0.95rem'>"
            + (f"<img src='{team_logo(t)}' style='width:20px;height:20px;object-fit:contain'>" if team_logo(t) else "")
            + f"<span>{team_label(t)}</span></div>" for t in mrow["teams"])
        c[3].markdown(
            f"<div style='border:1px solid rgba(128,128,128,0.2);border-radius:8px;padding:12px 14px;height:100%'>"
            f"<div style='font-size:0.875rem;margin-bottom:2px'>함께한 팀 ({len(mrow['teams'])}팀)</div>"
            f"{team_lines}</div>", unsafe_allow_html=True)
        combos = (g.groupby(["my_champion", "champion"]).agg(세트=("win", "size"), 승=("win", "sum"))
                  .reset_index().sort_values(["세트", "승"], ascending=False).head(10))
        if not combos.empty:
            show_table(pd.DataFrame({
                "아이콘A": combos["my_champion"].map(champ.icon).values,
                f"{me} 챔피언": combos["my_champion"].map(champ.name_ko).values,
                "아이콘B": combos["champion"].map(champ.icon).values,
                f"{display_name(mate)} 챔피언": combos["champion"].map(champ.name_ko).values,
                "세트": combos["세트"].values,
                "승률": (combos["승"] / combos["세트"]).values,
            }), icons={f"{me} 챔피언": "아이콘A", f"{display_name(mate)} 챔피언": "아이콘B"}, bars=("승률",))
        if st.button(f"{display_name(mate)} 선수 정보 보기", key=f"mate_go_{player}"):
            go_player(mate)

# ------------------------------------------------------------------ 플레이 유형
with tab_style:
    clusters, profiles = style_clusters()
    pool = clusters[clusters["role"] == role]
    own = pool[pool["player"] == player].sort_values("year")
    st.caption(
        f"LCK {ROLE_KO.get(role)} 선수-시즌 {len(pool)}개(한 시즌 {MIN_GAMES}경기 이상)를 "
        f"{', '.join(STYLE_FEATURES.values())} 6개 지표로 표준화한 뒤 KMeans로 4개 유형으로 나눴습니다. "
        "유형 이름은 각 군집의 평균 특징과 가장 잘 맞는 이름을 자동으로 붙인 것입니다.")
    if own.empty:
        st.info(f"이 선수는 LCK에서 한 시즌 {MIN_GAMES}경기 이상 뛴 기록이 없어 유형 분석 대상이 아닙니다.")
    else:
        st.markdown("**시즌별 플레이 유형**")
        cols = st.columns(min(len(own), 6))
        for i, (_, r) in enumerate(own.tail(6).iterrows()):
            with cols[i].container(border=True):
                st.caption(f"{r['year']} · {r['team']}")
                st.markdown(f"<span style='color:{STYLE_COLOR[r['style']]};font-weight:700'>{r['style']}</span>",
                            unsafe_allow_html=True)

        left, right = st.columns([3, 2])
        with left:
            fig = px.scatter(pool, x="pc1", y="pc2", color="style", color_discrete_map=STYLE_COLOR,
                             hover_data={"player": True, "year": True, "team": True, "pc1": False, "pc2": False},
                             opacity=0.35)
            fig.add_trace(go.Scatter(x=own["pc1"], y=own["pc2"], mode="markers+text+lines",
                                     text=own["year"].astype(str), textposition="top center",
                                     marker=dict(size=12, color="black", symbol="star"),
                                     line=dict(color="black", width=1, dash="dot"),
                                     name=display_name(player)))
            fig.update_layout(height=420, margin=dict(t=30, b=10), legend_title=None,
                              title=dict(text="유형 지도 (주성분 분석으로 2차원 축소)", font_size=14),
                              xaxis_title="주성분 1", yaxis_title="주성분 2")
            st.plotly_chart(fig, width="stretch")
        with right:
            prof = profiles[profiles["role"] == role].set_index("style")[list(STYLE_FEATURES)]
            prof.columns = list(STYLE_FEATURES.values())
            fig = px.imshow(prof, color_continuous_scale="RdBu_r", zmin=-1.5, zmax=1.5, text_auto=".1f",
                            aspect="auto")
            fig.update_layout(height=420, margin=dict(t=30, b=10), coloraxis_showscale=False,
                              title=dict(text="유형별 평균 특징 (표준점수)", font_size=14))
            st.plotly_chart(fig, width="stretch")
        for name, (desc, _) in ARCHETYPES.items():
            if name in prof.index:
                st.markdown(f"- <span style='color:{STYLE_COLOR[name]};font-weight:700'>{name}</span>: {desc}",
                            unsafe_allow_html=True)

        st.markdown("**비슷한 플레이 스타일의 선수**")
        target = st.selectbox("기준 시즌", own["year"].tolist()[::-1], format_func=lambda y: f"{y}년")
        sim = similar_players(player, target, role)
        show_table(sim.assign(선수=sim["player"].map(display_name))[["선수", "year", "team", "style", "distance"]]
                   .rename(columns={"year": "시즌", "team": "팀", "style": "유형", "distance": "거리"}),
                   fmt={"시즌": "{:d}", "거리": "{:.2f}"})
        st.caption("거리는 표준화한 플레이 지표 사이의 거리로, 작을수록 비슷합니다.")
