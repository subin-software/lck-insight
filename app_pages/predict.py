"""🔮 승부 예측: 두 팀(과 챔피언 조합)을 고르면 머신러닝 모델이 승리 확률을 예측한다."""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from utils import champions as champ
from utils.data_loader import has_data, load_champions
from utils.model import (FEATURES, TEST_FROM, champ_pool, contributions, current_roster, era_roster,
                         era_state, era_teams, era_years, evaluate, final_model, importances, player_champ,
                         predict, predict_era, series_prob, signature_champs, team_state)
from utils.draft import (DRAFT_ORDER, FLAG_KO, ROLES, Side, auto_role, board, draft_board, era_champs, main_roles,
                         meta_year_of, move_pick, pick_flags, reassign,
                         projected, recommend, references, timeline)
from utils.teams import ROLE_KO, ROLE_ORDER, display_name, season_aliases, team_games, team_info

A_COLOR, B_COLOR = "#C89B3C", "#3B82F6"

st.title("🔮 승부 예측")
st.caption("두 팀을 고르면 머신러닝 모델이 한 세트를 이길 확률을 예측합니다. 양 팀 챔피언 조합을 넣으면 "
           "조합까지 반영하고, 챔피언을 바꿨을 때 승률이 어떻게 달라지는지도 비교할 수 있습니다. "
           "**연도별 팀** 모드에서는 2017 SK Telecom T1 vs 2025 Gen.G처럼 서로 다른 시대의 팀도 맞붙여 볼 수 있습니다.")

if not has_data():
    st.warning("아직 수집된 데이터가 없습니다.")
    st.stop()

with st.spinner("모델을 준비하는 중입니다 (처음 한 번만 걸립니다)..."):
    _, best_name, _ = final_model()
    report = evaluate()

tab_predict, tab_draft, tab_perf, tab_how = st.tabs(["🔮 예측하기", "🎯 밴픽 시뮬레이터", "📊 모델 성능",
                                                     "ℹ️ 예측 방법"])

info = team_info()


def logo_html(team, size=56):
    """선택한 팀 로고 (아직 안 골랐으면 빈 틀)."""
    url = info.at[team, "logo"] if team and team in info.index else None
    inner = (f"<img src='{url}' style='width:{size}px;height:{size}px;object-fit:contain'>" if url
             else f"<span style='font-size:{size // 2}px;opacity:0.3'>🛡️</span>")
    return (f"<div style='height:{size + 18}px;display:flex;align-items:flex-end;justify-content:center'>"
            f"{inner}</div>")


def region(t: str) -> str:
    return info.at[t, "region"] if t in info.index else ""


def choose_teams(k: str) -> dict:
    """대결 방식(현재 팀 / 연도별 팀)과 두 팀·진영 선택. 예측하기와 밴픽 시뮬레이터가 함께 쓴다 (k: 위젯 키 앞부분)."""
    mode = st.segmented_control("대결 방식", ["현재 팀", "연도별 팀"], default="현재 팀", key=f"{k}_mode",
                                help="연도별 팀: 각 팀의 그해 마지막 경기 직후 실력으로 시대를 넘어 가상 대결")
    era = mode == "연도별 팀"
    year_a = year_b = None
    if era:
        years = era_years()
        l1, c1, c2, c3, l3 = st.columns([1, 4, 2, 4, 1], vertical_alignment="bottom")
        year_a = c1.selectbox("A팀 연도", years, index=None, placeholder="연도를 선택하세요", key=f"{k}_ya")
        year_b = c3.selectbox("B팀 연도", years, index=None, placeholder="연도를 선택하세요", key=f"{k}_yb")
        opts_a = era_teams(year_a) if year_a else pd.DataFrame(columns=["team", "elo"])
        opts_b = era_teams(year_b) if year_b else pd.DataFrame(columns=["team", "elo"])
        elo_a, elo_b = dict(zip(opts_a["team"], opts_a["elo"])), dict(zip(opts_b["team"], opts_b["elo"]))
        team_a = c1.selectbox("A팀", list(opts_a["team"]), index=None, placeholder="A팀을 선택하세요",
                              format_func=lambda t: f"{t} · {region(t)} · Elo {elo_a[t]:.0f}",
                              disabled=year_a is None, key=f"{k}_ta")
        side = c2.radio("A팀 진영", ["블루", "레드"], horizontal=False, key=f"{k}_side")
        team_b = c3.selectbox("B팀", [t for t in opts_b["team"] if not (t == team_a and year_b == year_a)],
                              index=None, placeholder="B팀을 선택하세요",
                              format_func=lambda t: f"{t} · {region(t)} · Elo {elo_b[t]:.0f}",
                              disabled=year_b is None, key=f"{k}_tb")
        st.caption("Elo·최근 흐름은 각 팀의 **그해 마지막 경기 직후** 값이고, 챔피언·선수 숙련도는 그 팀이 뛰던 시대의 "
                   "기록으로 계산합니다. 서로 다른 시대의 팀은 맞붙은 적이 없어 상대 전적은 반반으로 둡니다.")
    else:
        tg = team_games()
        last = tg["datetime_kst"].max()
        show_all = st.toggle("과거 팀도 목록에 보이기", value=False, key=f"{k}_all",
                             help="끄면 최근 1년 안에 경기한 팀만 보입니다.")
        pool = tg if show_all else tg[tg["datetime_kst"] >= last - pd.Timedelta(days=365)]
        # 같은 팀의 여러 이름(예: AG.AL / Anyone's Legend)은 가장 최근에 쓴 이름 하나로
        teams = sorted(set(season_aliases(pool).values()), key=lambda t: -team_state(t)["elo"])

        def label(t: str) -> str:
            return f"{t} · {region(t)} · Elo {team_state(t)['elo']:.0f}"

        l1, c1, c2, c3, l3 = st.columns([1, 4, 2, 4, 1], vertical_alignment="bottom")
        team_a = c1.selectbox("A팀", teams, index=None, placeholder="A팀을 선택하세요", format_func=label,
                              key=f"{k}_ta")
        side = c2.radio("A팀 진영", ["블루", "레드"], horizontal=False, key=f"{k}_side")
        team_b = c3.selectbox("B팀", [t for t in teams if t != team_a], index=None,
                              placeholder="B팀을 선택하세요", format_func=label, key=f"{k}_tb")
    l1.markdown(logo_html(team_a), unsafe_allow_html=True)
    l3.markdown(logo_html(team_b), unsafe_allow_html=True)
    return {"era": era, "team_a": team_a, "year_a": year_a, "team_b": team_b, "year_b": year_b, "side": side}


# ------------------------------------------------------------------ 예측하기
with tab_predict:
    sel = choose_teams("pr")
    era, team_a, year_a, team_b, year_b, side = (sel[x] for x in ("era", "team_a", "year_a", "team_b", "year_b", "side"))

    # 화면에 보일 팀 이름 (연도별 팀이면 연도를 앞에 붙인다)
    name_a = f"{year_a} {team_a}" if era and team_a else team_a
    name_b = f"{year_b} {team_b}" if era and team_b else team_b

    def run_predict(a_blue, lineup_a, lineup_b):
        if era:
            return predict_era((team_a, year_a), (team_b, year_b), a_blue, lineup_a, lineup_b)
        return predict(team_a, team_b, a_blue, lineup_a, lineup_b)

    def state(team, year):
        return era_state(team, year) if era else team_state(team)

    champs = load_champions().sort_values("name_ko")
    champ_options = list(champs["champion"])
    champ_label = dict(zip(champs["champion"], champs["name_ko"]))

    def pick_lineup(col, team: str, roster: dict, key: str, taken: set, year=None) -> list[tuple[str, str]]:
        """포지션별 챔피언 선택. 선수가 최근 많이 쓴 챔피언을 ★로 목록 위에 보여준다."""
        lineup = []
        for role in ROLE_ORDER:
            player = roster.get(role)
            sig = [c for c, _, _ in signature_champs(player, 6, year)] if player else []
            opts = sig + [c for c in champ_options if c not in sig]

            def fmt(c, s=frozenset(sig), pl=player):
                if c in s:
                    return f"★ {champ_label.get(c, c)} ({player_champ(pl, c, year)['games']:.0f}판)"
                return champ_label.get(c, c)

            choice = col.selectbox(f"{ROLE_KO[role]} · {display_name(player) if player else '?'}",
                                   [c for c in opts if c not in taken], index=None,
                                   placeholder="챔피언 (선택)", format_func=fmt, key=f"{key}_{year}_{team}_{role}")
            if choice:
                lineup.append((player, choice))
                taken.add(choice)
        return lineup

    def render_prediction():
        if team_a is None or team_b is None:
            st.info("👆 **A팀과 B팀**을 선택하면 예측 결과가 나타납니다.")
            return

        with st.expander("🧩 포지션별 챔피언 넣기 (선택)", expanded=False):
            st.caption(("각 팀의 **그해 주전 선수**(가장 많은 세트에 나온 선수) 기준이고, ★는 그해 말까지 그 선수가 많이 쓴 챔피언입니다. "
                        if era else "각 팀의 **가장 최근 경기 출전 선수** 기준입니다. ★는 그 선수가 최근 많이 쓴 챔피언이고, ")
                       + "괄호 안은 시간 가중 경기 수입니다. 비워 둔 포지션은 '보통 선수' 값으로 계산됩니다.")
            d1, d2 = st.columns(2)
            d1.markdown(f"**{name_a}**")
            d2.markdown(f"**{name_b}**")
            taken: set = set()
            roster_a = era_roster(team_a, year_a) if era else current_roster(team_a)
            roster_b = era_roster(team_b, year_b) if era else current_roster(team_b)
            lineup_a = pick_lineup(d1, team_a, roster_a, "la", taken, year_a)
            lineup_b = pick_lineup(d2, team_b, roster_b, "lb", taken, year_b)

        a_blue = side == "블루"
        p, feats = run_predict(a_blue, lineup_a, lineup_b)

        fig = go.Figure()
        fig.add_bar(y=[""], x=[p], orientation="h", marker_color=A_COLOR, name=name_a,
                    text=f"{name_a} {p:.0%}", textposition="inside", insidetextanchor="start")
        fig.add_bar(y=[""], x=[1 - p], orientation="h", marker_color=B_COLOR, name=name_b,
                    text=f"{1 - p:.0%} {name_b}", textposition="inside", insidetextanchor="end")
        fig.update_layout(barmode="stack", height=110, showlegend=False, margin=dict(t=5, b=5, l=5, r=5),
                          xaxis=dict(visible=False, range=[0, 1]), yaxis=dict(visible=False),
                          font=dict(size=16, color="white"))
        b1, b2, b3 = st.columns([1, 10, 1], vertical_alignment="center")
        b1.markdown(logo_html(team_a, 44), unsafe_allow_html=True)
        b2.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        b3.markdown(logo_html(team_b, 44), unsafe_allow_html=True)

        m = st.columns(3)
        m[0].metric(f"{name_a} 세트 승리 확률", f"{p:.1%}", border=True)
        m[1].metric("3판 2선승(Bo3) 승리 확률", f"{series_prob(p, 3):.1%}", border=True)
        m[2].metric("5판 3선승(Bo5) 승리 확률", f"{series_prob(p, 5):.1%}", border=True)
        st.caption("시리즈 확률은 세트마다 같은 확률로 이긴다고 가정해 계산한 값입니다.")

        left, right = st.columns(2)
        with left:
            st.markdown("**판단 근거** (오른쪽일수록 A팀에 유리)")
            contrib = contributions(feats)
            if contrib is not None:
                cdf = contrib.reset_index()
                cdf.columns = ["요인", "기여도"]
                cdf["유리한 팀"] = cdf["기여도"].map(lambda v: name_a if v >= 0 else name_b)
                fig = px.bar(cdf, x="기여도", y="요인", orientation="h", color="유리한 팀",
                             color_discrete_map={name_a: A_COLOR, name_b: B_COLOR})
                fig.update_layout(height=320, margin=dict(t=10, b=10), legend_title=None, yaxis_title=None,
                                  xaxis_title="기여도 (로그 오즈)")
                st.plotly_chart(fig, width="stretch")
        with right:
            sa, sb = state(team_a, year_a), state(team_b, year_b)
            rows = [("Elo 레이팅", f"{sa['elo']:.0f}", f"{sb['elo']:.0f}"),
                    ("최근 10세트 승률", f"{sa['form']:.0%}", f"{sb['form']:.0%}"),
                    ("상대 전적 (최근 20세트)", "-" if era else f"{feats['h2h']:.0%}", "-" if era else f"{1 - feats['h2h']:.0%}"),
                    ("진영", side, "레드" if a_blue else "블루")]

            def avg_mastery(lineup):
                if not lineup:
                    return "-"
                return f"{sum(player_champ(pl, c, year_a if lineup is lineup_a else year_b)['mastery'] for pl, c in lineup) / len(lineup):.0%}"

            if lineup_a or lineup_b:
                rows.append(("입력한 챔피언 숙련도 평균", avg_mastery(lineup_a), avg_mastery(lineup_b)))
            st.markdown("**입력된 특성 값**")
            st.dataframe(pd.DataFrame(rows, columns=["항목", name_a, name_b]), hide_index=True, width="stretch")

        # ---------------------------------------------------- 조합 비교
        st.markdown("#### 🔄 챔피언을 바꾸면?")
        if not lineup_a:
            st.caption("위에서 A팀 챔피언을 1개 이상 넣으면, 그 포지션 선수가 다른 챔피언을 골랐을 때 "
                       "예상 승률이 어떻게 달라지는지 비교할 수 있습니다.")
            return
        slot = st.selectbox("바꿔 볼 A팀 포지션", range(len(lineup_a)),
                            format_func=lambda i: f"{display_name(lineup_a[i][0])} · "
                                                  f"{champ_label.get(lineup_a[i][1], lineup_a[i][1])}")
        player = lineup_a[slot][0]
        used = {c for _, c in lineup_a} | {c for _, c in lineup_b}
        candidates = sorted((set(champ_pool(year=year_a)) | {c for c, _, _ in signature_champs(player, 15, year_a)}) - used)
        rows = []
        for c in candidates:
            new = [(pl, c) if i == slot else (pl, ch) for i, (pl, ch) in enumerate(lineup_a)]
            q, _ = run_predict(a_blue, new, lineup_b)
            pc = player_champ(player, c, year_a)
            rows.append({"아이콘": champ.icon(c), "챔피언": champ_label.get(c, c), "예상 승률": q,
                         "변화": (q - p) * 100, "선수 경험": pc["games"], "선수 숙련도": pc["mastery"]})
        alt = pd.DataFrame(rows).sort_values("예상 승률", ascending=False)
        best, worst = alt.head(8), alt.tail(5).iloc[::-1]
        l2, r2 = st.columns(2)
        cfg = {"아이콘": st.column_config.ImageColumn(width="small"),
               "예상 승률": st.column_config.NumberColumn(format="percent"),
               "변화": st.column_config.NumberColumn(format="%+.1f%%p", help="현재 조합 대비 예상 승률 변화 (%p)"),
               "선수 경험": st.column_config.NumberColumn(format="%.0f판", help="시간 가중 경기 수 (1년 지나면 절반)"),
               "선수 숙련도": st.column_config.NumberColumn(format="percent", help="그 챔피언으로 거둔 보정 승률")}
        l2.markdown(f"**{display_name(player)}에게 추천하는 챔피언**")
        l2.dataframe(best, hide_index=True, width="stretch", column_config=cfg)
        r2.markdown("**바꾸면 불리해지는 챔피언**")
        r2.dataframe(worst, hide_index=True, width="stretch", column_config=cfg)
        st.caption("선수가 많이 써 봤고 잘했던 챔피언일수록 예상 승률이 올라갑니다. "
                   "팀 실력(Elo) 차이가 더 큰 요인이라 변화 폭은 몇 %p 수준입니다.")

    render_prediction()

# ------------------------------------------------------------------ 밴픽 시뮬레이터
PHASES = [(6, "1차 밴"), (12, "1차 픽"), (16, "2차 밴"), (20, "2차 픽")]
SIDE_KO = {"blue": "🔵 블루", "red": "🔴 레드"}


def phase_name(i: int) -> str:
    return next(name for end, name in PHASES if i < end)


def render_draft(sel: dict) -> None:
    era, a_blue = sel["era"], sel["side"] == "블루"
    champs = load_champions()
    name_ko = dict(zip(champs["champion"], champs["name_ko"]))
    icon = dict(zip(champs["champion"], champs["icon"]))

    def make_side(t, y):
        return Side(t, y, era_roster(t, y) if era else current_roster(t), f"{y} {t}" if era else t)

    A, B = make_side(sel["team_a"], sel["year_a"]), make_side(sel["team_b"], sel["year_b"])
    meta_year = None
    if era and A.year != B.year:
        opts = ["각자 시대", f"{A.year}년 메타", f"{B.year}년 메타"]
        choice = st.radio("메타 기준", opts, horizontal=True, key="bp_meta",
                          help="각자 시대: 두 팀의 챔피언을 각자 뛰던 해의 메타로 평가합니다. "
                               "한 해를 고르면 두 팀 모두 그해 메타로 평가합니다 (선수 숙련도는 각자 시대 그대로).")
        meta_year = None if choice == opts[0] else (A.year if choice == opts[1] else B.year)

    sig = (era, A.team, A.year, B.team, B.year, a_blue, meta_year)
    if st.session_state.get("bp_sig") != sig:          # 팀·진영·메타가 바뀌면 처음부터
        st.session_state["bp_sig"], st.session_state["bp_steps"] = sig, []
    steps: list = st.session_state["bp_steps"]
    blue, red = (A, B) if a_blue else (B, A)
    n = len(steps)
    done = n >= len(DRAFT_ORDER)
    bd = board(steps)

    # ---- 진행 상황·되돌리기
    b1, b2, b3 = st.columns([6, 1.2, 1.2], vertical_alignment="center")
    if done:
        b1.success("밴픽 완료! 포지션이 다르면 챔피언을 누른 뒤 같은 팀의 다른 칸을 눌러 바꿀 수 있습니다.")
    else:
        b1.markdown(f"**{n + 1} / {len(DRAFT_ORDER)} · {phase_name(n)}**")
    if b2.button("↩ 되돌리기", disabled=n == 0, width="stretch", key="bp_undo"):
        steps.pop()
        reassign(steps, "blue", blue)
        reassign(steps, "red", red)
        st.session_state["bp_ver"] = st.session_state.get("bp_ver", 0) + 1
        st.rerun()
    if b3.button("⟲ 처음부터", disabled=n == 0, width="stretch", key="bp_reset"):
        steps.clear()
        st.rerun()

    # ---- 밴픽 화면: 블루 팀 | 예상 승률·추천·챔피언 고르기 | 레드 팀
    def ch(c):
        return {"icon": icon.get(c, ""), "name": name_ko.get(c, c)} if c else None

    def warning(c, r, year):
        flags = pick_flags(c, r, year) if c else []
        notes = {"role": f"{name_ko.get(c, c)}은(는) 프로 경기에서 {ROLE_KO[r]}로 거의 쓰이지 않았습니다",
                 "meta": f"{name_ko.get(c, c)}은(는) {year - 1}~{year}년 프로 경기에 나오지 않았습니다"}
        return " · ".join(FLAG_KO[f] for f in flags), ". ".join(notes[f] for f in flags) + (
            " → 예상 승률을 낮춰 계산합니다" if flags else "")

    def panel(key, team: Side):
        logo = info.at[team.team, "logo"] if team.team in info.index else None
        year = meta_year_of(team, meta_year)
        picks = []
        for r in ROLES:
            c = bd[key]["picks"].get(r)
            warn, note = warning(c, r, year)
            picks.append({"role": r, "role_ko": ROLE_KO[r], "player": display_name(team.roster[r]) if r in team.roster else "?",
                          "champ": ch(c), "warn": warn, "warn_note": note})
        return {"label": team.label, "logo": logo if isinstance(logo, str) else "", "side_ko": SIDE_KO[key][2:],
                "bans": [ch(c) for c in bd[key]["bans"]] + [None] * (5 - len(bd[key]["bans"])), "picks": picks}

    tl = timeline(A, B, a_blue, steps, meta_year)
    p_proj, p_fixed = projected(A, B, a_blue, steps, meta_year)
    data = {"step": n, "ver": st.session_state.get("bp_ver", 0), "blue": panel("blue", blue), "red": panel("red", red),
            "prob": {"blue": p_proj if a_blue else 1 - p_proj}, "active": None, "items": [], "recs": [],
            "status": "", "hint": "", "rec_title": ""}
    if not done:
        side, action = DRAFT_ORDER[n]
        actor = blue if side == "blue" else red
        act_ko = "밴" if action == "ban" else "픽"
        open_roles = [r for r in ROLES if r not in bd[side]["picks"]]
        meta_of_actor = meta_year if meta_year is not None else actor.year
        known = era_champs(meta_of_actor)
        roles = main_roles()
        items = []
        for c in champs.sort_values("name_ko")["champion"]:
            state, note = "ok", name_ko.get(c, c)
            if c in bd["used"]:
                state, note = "used", f"{name_ko.get(c, c)} (이미 밴·픽됨)"
            elif c not in known:
                state = "dim"
                note = (f"{name_ko.get(c, c)}: {meta_of_actor}년까지 프로 경기 기록 없음 (고를 수는 있음)"
                        if meta_of_actor else f"{name_ko.get(c, c)}: 프로 경기 기록 없음")
            items.append({"id": c, "name": name_ko.get(c, c), "icon": icon.get(c, ""),
                          "roles": roles.get(c, []), "state": state, "note": note})
        rec = recommend(A, B, a_blue, steps, meta_year)
        recs = [] if rec.empty else [
            {"id": r.champ, "name": name_ko.get(r.champ, r.champ), "icon": icon.get(r.champ, ""), "role": r.role,
             "gain": float(r.gain * 100),
             "sub": f"{ROLE_KO[r.role]} {display_name(r.player)}",
             "note": (f"{display_name(r.player)}의 {name_ko.get(r.champ, r.champ)}: 경험 {r.games:.0f}판, "
                      f"숙련도 {r.mastery:.0%}" + (" (상대 선수의 주력 챔피언)" if action == "ban" else ""))}
            for r in rec.itertuples()]
        data.update(
            active={"side": side, "action": action, "open_roles": open_roles}, items=items, recs=recs,
            status=f"<b class='{side}'>{SIDE_KO[side][2:]} {actor.label}</b>의 <b>{act_ko}</b> 차례",
            rec_title=(f"추천 밴 (상대 주력 챔피언 중 막으면 {actor.label} 승률이 가장 오르는 순)" if action == "ban"
                       else f"추천 픽 ({actor.label} 선수들의 주력 챔피언 중 승률이 가장 오르는 순)"),
            hint=("회색은 그 시대 프로 경기 기록이 없는 챔피언입니다."
                  + (" 픽 포지션은 자동으로 정해지며, 왼쪽·오른쪽의 빈 칸을 눌러 직접 지정할 수 있습니다. "
                     "그 포지션에서 거의 안 쓰인 챔피언이나 메타 밖 챔피언을 픽하면 ⚠ 표시와 함께 승률이 내려갑니다. "
                     "여러 포지션이 가능한 챔피언은 픽할 때마다 팀 전체를 다시 배치하고, 픽한 챔피언을 누른 뒤 "
                     "같은 팀의 다른 칸을 누르면 자리를 바꿀 수 있습니다."
                     if action == "pick" else "")))
    clicked, moved = draft_board(data, key="bp_board")
    if clicked and not done:
        step_s, champ_id, role = (clicked.split("|") + ["", "", ""])[:3]
        if step_s == str(n) and champ_id and champ_id not in bd["used"]:
            if action == "pick":
                pinned = role in open_roles                    # 빈칸을 눌러 포지션을 지정한 경우만 고정
                steps.append({"side": side, "action": "pick", "champ": champ_id,
                              "role": role if pinned else auto_role(champ_id, open_roles), "pin": pinned})
                reassign(steps, side, actor)                   # 플렉스 픽: 그 팀 챔피언 전체를 다시 배치
            else:
                steps.append({"side": side, "action": "ban", "champ": champ_id, "role": None})
            st.session_state["bp_ver"] = st.session_state.get("bp_ver", 0) + 1
            st.rerun()
    if moved:
        ver_s, mside, src, dst = (moved.split("|") + ["", "", "", ""])[:4]
        if ver_s == str(data["ver"]) and mside in ("blue", "red") and src in ROLES and dst in ROLES:
            move_pick(steps, mside, src, dst)
            st.session_state["bp_ver"] = st.session_state.get("bp_ver", 0) + 1
            st.session_state["bp_moved_ver"] = st.session_state["bp_ver"]   # 자리 바꾸기는 '방금 선택'이 아님
            st.rerun()

    # ---- 예상 승률 자세히
    delta = (tl[-1] - tl[-2]) * 100 if len(tl) > 1 else None
    if st.session_state.get("bp_moved_ver") == st.session_state.get("bp_ver"):
        delta = None
    m = st.columns(3)
    m[0].metric(f"{A.label} 예상 세트 승률", f"{p_proj:.1%}",
                f"{delta:+.1f}%p (방금 선택)" if delta is not None else None, border=True,
                help="아직 고르지 않은 포지션은 그 선수가 남은 주력 챔피언을 고른다고 보고 계산한 승률. "
                     "⚠ 포지션 불일치 픽은 약 12%p, 메타 밖 픽은 약 5%p 낮춰 계산합니다(규칙 보정, 아래 설명 참고)")
    m[1].metric("확정된 픽만 반영", f"{p_fixed:.1%}", border=True,
                help="고른 챔피언만 반영하고, 빈 포지션은 '보통 선수' 값으로 계산한 승률")
    m[2].metric("5판 3선승(Bo5) 예상", f"{series_prob(p_proj, 5):.1%}", border=True)

    labels = ["시작"] + [f"{i + 1}. {SIDE_KO[s['side']][2:]} {'밴' if s['action'] == 'ban' else '픽'} "
                        f"{name_ko.get(s['champ'], s['champ'])}" for i, s in enumerate(steps)]
    fig = go.Figure()
    fig.add_scatter(x=list(range(len(tl))), y=tl, mode="lines+markers", line=dict(color=A_COLOR, width=3),
                    hovertext=labels, hoverinfo="text+y", name=A.label)
    fig.add_hline(y=0.5, line_dash="dot", line_color="gray")
    fig.update_layout(height=230, margin=dict(t=30, b=10, l=10, r=10), showlegend=False,
                      title=dict(text=f"단계별 {A.label} 예상 승률", font_size=14),
                      yaxis=dict(tickformat=".0%", range=[min(tl + [0.45]) - 0.02, max(tl + [0.55]) + 0.02]),
                      xaxis=dict(title="밴픽 단계", range=[-0.5, len(DRAFT_ORDER) + 0.5], dtick=2))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    # ---- 참고 기록 (모델에는 쓰지 않음)
    lanes, duos = references(steps, a_blue)
    with st.expander("⚠ 포지션 불일치 · 메타 밖 픽 보정이란?"):
        st.markdown(
            "- **포지션 불일치**: 2016년 이후 LCK·국제전에서 그 챔피언이 그 포지션으로 쓰인 비율이 5% 미만인 픽 "
            "(예: 미드를 이미 픽했는데 미드 전용 챔피언을 또 골라 서포터에 들어간 경우). 50% 근처에서 약 **12%p** 낮춥니다.\n"
            "- **메타 밖**: 메타 기준 연도와 그 전년도 프로 경기에 한 번도 나오지 않은 챔피언. 약 **5%p** 낮춥니다.\n"
            "- 실제 프로 경기에서는 이런 픽이 준비된 전략일 때만 나와 오히려 승률이 50%를 조금 넘습니다"
            "(포지션 비율 5% 미만 1,383건 52.4%, 최근 1년 0판 472건 52.1%). 그래서 예측 모델은 이런 픽을 벌할 수 없고, "
            "준비 없이 아무 챔피언이나 고를 수 있는 시뮬레이터에서만 **규칙으로** 보정합니다. 보정 크기는 데이터가 아니라 "
            "판단으로 정한 값이며, 모델 성능 평가에는 들어가지 않습니다.\n"
            "- 밴에는 보정이 없습니다. 상대 선수의 주력 챔피언이 아닌 챔피언을 밴하면 승률이 거의 바뀌지 않습니다.")

    with st.expander("📚 참고 기록: 맞라인 상대 전적 · 함께 쓴 조합 (승률 계산에는 쓰지 않음)",
                     expanded=bool(len(lanes) or len(duos))):
        st.caption("2016년 이후 LCK·국제전 전체 기록을 모은 전적입니다. 상성·시너지를 예측 모델에 넣어 시험했지만 "
                   "무작위로 섞은 대조군보다 나아지지 않아 승률 계산에는 넣지 않았고, 참고용으로만 보여 줍니다.")

        def record(w, n):
            return f"{w}승 {n - w}패 ({w / n:.0%})" if n else "기록 없음"

        if len(lanes):
            st.markdown("**맞라인 상대 전적** (A팀 챔피언 기준)")
            st.dataframe(pd.DataFrame({
                "포지션": lanes["role"].map(ROLE_KO),
                A.label: lanes["a"].map(lambda c: name_ko.get(c, c)),
                B.label: lanes["b"].map(lambda c: name_ko.get(c, c)),
                "전적": [record(w, n) for w, n in zip(lanes["w"], lanes["n"])]}), hide_index=True, width="stretch")
        if len(duos):
            st.markdown("**함께 쓴 조합 전적** (바텀 듀오 · 정글-미드 · 정글-탑)")
            st.dataframe(pd.DataFrame({
                "팀": duos["team"].map({"A": A.label, "B": B.label}),
                "조합": [f"{ROLE_KO[r1]} {name_ko.get(c1, c1)} + {ROLE_KO[r2]} {name_ko.get(c2, c2)}"
                       for r1, c1, r2, c2 in zip(duos["r1"], duos["c1"], duos["r2"], duos["c2"])],
                "전적": [record(w, n) for w, n in zip(duos["w"], duos["n"])]}), hide_index=True, width="stretch")
        if not len(lanes) and not len(duos):
            st.caption("같은 포지션끼리, 또는 한 팀의 듀오가 모두 픽되면 여기에 전적이 나타납니다.")


with tab_draft:
    acc = report["models"][best_name]["정확도"]
    st.warning(
        f"**⚠️ 참고용 시뮬레이션입니다. 실제 결과와 다를 수 있습니다.**  \n"
        f"예상 승률은 {TEST_FROM.year - 1}년까지의 LCK·국제전 {report['n_train']:,}세트로 학습한 승부 예측 모델"
        f"(이후 경기로 평가한 정확도 약 {acc:.0%})이 **팀 실력(Elo·최근 흐름), 진영, 고른 챔피언의 그 시대 승률, "
        f"선수의 그 챔피언 숙련도·경험**으로 계산한 값입니다. 아직 고르지 않은 포지션은 선수가 주력 챔피언을 고른다고 "
        f"가정하고, 포지션 불일치·메타 밖 픽은 데이터가 아닌 **규칙으로** 승률을 낮춥니다. 맞라인 상성·조합 시너지, "
        f"패치 변화, 선수 컨디션·전략 준비는 반영하지 않으며, 시대가 다른 팀의 대결은 실제로 검증할 수 없는 가상 대결입니다.")
    st.caption("공식 대회 순서(밴 6 → 픽 6 → 밴 4 → 픽 4)대로 챔피언을 고르면, 고를 때마다 예상 승률이 바뀝니다. "
               "아직 고르지 않은 포지션은 그 선수가 **남은 주력 챔피언**을 고른다고 보고 계산하므로, "
               "상대 선수의 주력 챔피언을 밴하면 확률이 움직입니다.")
    dsel = choose_teams("bp")
    if dsel["team_a"] is None or dsel["team_b"] is None:
        st.info("👆 **A팀과 B팀**을 선택하면 밴픽을 시작할 수 있습니다.")
    else:
        render_draft(dsel)

# ------------------------------------------------------------------ 모델 성능
with tab_perf:
    st.markdown(f"**평가 방법**: {TEST_FROM.year - 1}년까지 {report['n_train']:,}세트로 학습하고, "
                f"{TEST_FROM.year}년 이후 {report['n_test']:,}세트로 평가했습니다 (미래 경기로 평가하는 시간 순 분할).")
    rows = [{"방법": name, "정확도": v["정확도"], "로그 손실": v["로그 손실"], "AUC": v["AUC"]}
            for name, v in report["models"].items()]
    rows.append({"방법": "개선 전: 로지스틱 회귀 (선수 챔피언 숙련도 제외)", **report["before"]})
    rows += [{"방법": f"기준선: {k}", "정확도": v} for k, v in report["baseline"].items()]
    perf = pd.DataFrame(rows)
    st.dataframe(perf, hide_index=True, width="stretch", column_config={
        "정확도": st.column_config.ProgressColumn(format="percent", min_value=0.5, max_value=0.75),
        "로그 손실": st.column_config.NumberColumn(format="%.3f", help="낮을수록 확률 예측이 정확합니다."),
        "AUC": st.column_config.NumberColumn(format="%.3f", help="1에 가까울수록 승패를 잘 구분합니다.")})
    st.success(f"최종 모델: **{best_name}** (확률의 질을 나타내는 로그 손실이 가장 낮은 모델)")
    st.caption("**챔피언 요인 개선**: 처음에는 챔피언의 전체 메타 승률만 썼는데, 프로 경기에서는 대부분 50% 근처라 "
               "예측에 거의 도움이 되지 않았습니다. 그래서 '그 선수가 그 챔피언을 얼마나 잘 다루는가'(숙련도·경험)를 "
               "추가했습니다. 정확도는 비슷하지만 로그 손실과 AUC가 좋아졌고, 챔피언 선택이 예측에 의미 있게 반영됩니다.")

    left, right = st.columns(2)
    with left:
        cm = report["models"][best_name]["confusion"]
        fig = px.imshow(cm, text_auto=True, color_continuous_scale="Blues",
                        x=["패배 예측", "승리 예측"], y=["실제 패배", "실제 승리"])
        fig.update_layout(height=320, margin=dict(t=30, b=10), coloraxis_showscale=False,
                          title=dict(text=f"혼동 행렬 ({best_name}, 블루 진영 팀 기준)", font_size=14))
        st.plotly_chart(fig, width="stretch")
    with right:
        imp = importances()
        fig = px.bar(x=imp.values, y=imp.index, orientation="h")
        fig.update_traces(marker_color=A_COLOR)
        fig.update_layout(height=320, margin=dict(t=30, b=10), xaxis_title="중요도", yaxis_title=None,
                          title=dict(text="특성 중요도 (표준화 계수 크기)", font_size=14))
        st.plotly_chart(fig, width="stretch")
    st.caption("프로 경기는 실력 차이가 크지 않은 팀끼리 맞붙는 경우가 많아, 공개 데이터만으로는 "
               "정확도 60%대 후반이 현실적인 수준입니다.")

# ------------------------------------------------------------------ 예측 방법
with tab_how:
    st.markdown("""
**1. 특성 만들기** — 2016년 이후 LCK·국제전 모든 세트를 시간 순으로 훑으면서, **그 경기 직전까지의 정보만으로**
다음 값을 계산합니다. 경기 결과를 미리 알고 계산하면(데이터 누수) 성능이 부풀려지기 때문입니다.
""")
    st.table(pd.DataFrame({
        "특성": list(FEATURES.values()),
        "계산 방법": [
            "모든 팀 1500점에서 시작, 세트마다 승패로 점수 갱신(K=24). 새 시즌엔 평균 쪽으로 25% 회귀. "
            "국제전 경기로 리그 간 실력 차이도 반영",
            "두 팀의 최근 10세트 승률 차이",
            "A팀이 블루 진영이면 1 (블루 진영 승률이 약간 높음)",
            "고른 챔피언들의 최근 승률 평균 차이. 120일마다 가중치가 절반으로 줄고, 표본이 적으면 50% 쪽으로 보정",
            "두 팀의 최근 20세트 상대 전적 승률",
            "출전 선수 5명이 '그 챔피언으로' 거둔 승률 평균의 차이. 1년마다 가중치 절반, 경기가 적으면 50% 쪽으로 보정. "
            "LCK 출신 선수의 해외 리그 경기도 반영",
            "출전 선수 5명이 그 챔피언을 써 본 경기 수(로그) 평균의 차이 — 손에 익은 챔피언인지",
        ]}))
    st.markdown("""
**2. 모델 학습** — 로지스틱 회귀와 랜덤 포레스트를 학습합니다. 같은 경기를 반대 팀 시점으로 뒤집은 데이터도 넣어
진영과 팀 순서에 따른 치우침을 없앴습니다.

**3. 모델 선택** — 2025년 이후 경기로 평가해 확률 예측이 더 정확한(로그 손실이 낮은) 모델을 고릅니다.

**4. 예측** — 선택한 두 팀의 현재 상태(마지막 경기 기준)로 특성을 만들어 확률을 계산합니다.
A/B 순서를 바꿔도 결과가 정확히 반대가 되도록 양쪽 시점의 예측을 평균합니다.

**연도별 팀(가상 대결)** — 경기를 시간 순으로 훑을 때 각 팀의 **그해 마지막 경기 직후** Elo·최근 흐름과,
그해 말까지의 챔피언·선수-챔피언 기록을 연도별로 저장해 둡니다. 두 팀을 각자 자기 시대의 상태로 맞붙이며,
Elo는 매년 Worlds·MSI 같은 국제전으로 리그 사이가 이어져 있어 시대가 달라도 대략 비교할 수 있습니다.
다만 메타와 선수 수준 자체가 시대마다 다르므로 재미로 보는 가상 대결입니다.

**한계** — 선수 교체, 패치 변화, 경기 당일 컨디션은 반영하지 못합니다. 이름이 바뀐 팀은 하나의 팀으로 이어서 계산하지만,
로스터가 크게 바뀌어도 레이팅은 이어집니다.
""")
