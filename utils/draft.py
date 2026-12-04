"""밴픽 시뮬레이터: 공식 밴픽 순서, 예상 승률 계산, 추천 픽·밴, 참고 기록(맞라인 상성·듀오).

승률은 승부 예측 모델(utils/model.py)로만 계산한다. 맞라인 상성·듀오 시너지는 모델에 넣어 시험했지만
무작위 대조군보다 나아지지 않아 채택하지 않았고, 여기서는 '참고 기록'(전체 기간 누적 전적)으로만 보여 준다.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from utils.data_loader import load_players
from utils.model import final_model, predict, predict_era, signature_champs

ROLES = ["Top", "Jungle", "Mid", "Bot", "Support"]
DUOS = [("Bot", "Support"), ("Jungle", "Mid"), ("Jungle", "Top")]   # 함께 움직이는 의미 있는 쌍

# 공식 토너먼트 밴픽 순서 (블루/레드, 밴/픽) — 밴 6 → 픽 6 → 밴 4 → 픽 4
DRAFT_ORDER = (
    [("blue", "ban"), ("red", "ban")] * 3
    + [("blue", "pick"), ("red", "pick"), ("red", "pick"), ("blue", "pick"), ("blue", "pick"), ("red", "pick")]
    + [("red", "ban"), ("blue", "ban")] * 2
    + [("red", "pick"), ("blue", "pick"), ("blue", "pick"), ("red", "pick")]
)


@dataclass
class Side:
    """밴픽에 참여하는 한 팀."""
    team: str
    year: int | None          # 연도별 팀이면 연도, 현재 팀이면 None
    roster: dict              # 포지션 → 선수
    label: str                # 화면 표시 이름 (예: '2017 SK Telecom T1')


@st.cache_data
def champion_roles() -> dict[str, list[str]]:
    """챔피언 → 많이 쓰인 포지션 순서 (전체 기간 LCK·국제전)."""
    p = load_players()
    p = p[p["scope"].isin(["LCK", "INTL"])]
    cnt = p.groupby(["champion", "role"]).size().reset_index(name="n").sort_values("n", ascending=False)
    return {c: list(d["role"]) for c, d in cnt.groupby("champion", sort=False)}


@st.cache_data
def main_roles(min_share: float = 0.1) -> dict[str, list[str]]:
    """챔피언 → 주로 쓰인 포지션 (그 챔피언 출전의 10% 이상). 격자의 포지션 필터용."""
    p = load_players()
    p = p[p["scope"].isin(["LCK", "INTL"])]
    share = p.groupby("champion")["role"].value_counts(normalize=True)
    return {c: list(s[s >= min_share].index) for c, s in share.groupby(level=0, sort=False)
            for s in [s.droplevel(0)]}


@st.cache_data
def first_year() -> dict[str, int]:
    """챔피언이 프로 경기(LCK·국제전)에 처음 나온 해."""
    p = load_players()
    p = p[p["scope"].isin(["LCK", "INTL"])]
    return p.groupby("champion")["datetime_kst"].min().dt.year.to_dict()


@st.cache_data
def reference_tables() -> tuple[dict, dict]:
    """전체 기간 누적 (맞라인 상성, 듀오) 전적. 키 → (승, 경기 수).

    맞라인: (포지션, 내 챔피언, 상대 챔피언) / 듀오: (포지션1, 챔피언1, 포지션2, 챔피언2)
    """
    p = load_players()
    p = p[p["scope"].isin(["LCK", "INTL"])][["game_id", "team", "role", "champion", "win"]]
    lane, duo = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    comp = {k: (dict(zip(d["role"], d["champion"])), bool(d["win"].iloc[0])) for k, d in p.groupby(["game_id", "team"])}
    by_game = defaultdict(list)
    for (gid, _), v in comp.items():
        by_game[gid].append(v)
    for teams in by_game.values():
        for i, (c, won) in enumerate(teams):
            for r1, r2 in DUOS:
                if r1 in c and r2 in c:
                    s = duo[(r1, c[r1], r2, c[r2])]
                    s[0] += won
                    s[1] += 1
            if len(teams) == 2:
                o = teams[1 - i][0]
                for r in ROLES:
                    if r in c and r in o:
                        s = lane[(r, c[r], o[r])]
                        s[0] += won
                        s[1] += 1
    return {k: tuple(v) for k, v in lane.items()}, {k: tuple(v) for k, v in duo.items()}


# ---------------------------------------------------------------- 진행 상태
def board(steps: list[dict]) -> dict:
    """지금까지의 밴픽 → {'blue': {'bans': [...], 'picks': {포지션: 챔피언}}, 'red': ...}, 사용된 챔피언 집합."""
    out = {"blue": {"bans": [], "picks": {}}, "red": {"bans": [], "picks": {}}}
    for s in steps:
        if s["action"] == "ban":
            out[s["side"]]["bans"].append(s["champ"])
        else:
            out[s["side"]]["picks"][s["role"]] = s["champ"]
    used = {s["champ"] for s in steps if s["champ"]}
    return {**out, "used": used}


def auto_role(champ: str, open_roles: list[str]) -> str:
    """챔피언을 가장 많이 쓰인 포지션 중 아직 비어 있는 곳에 배정한다."""
    for r in champion_roles().get(champ, []):
        if r in open_roles:
            return r
    return open_roles[0]


# ---------------------------------------------------------------- 승률 계산
def best_available(side: Side, picks: dict, unavailable: set) -> dict:
    """빈 포지션을 그 선수의 주력 챔피언(그 시대 기준, 많이 쓴 순) 중 남은 것으로 채운 조합."""
    full, taken = dict(picks), set(unavailable) | set(picks.values())
    for role in ROLES:
        if role in full:
            continue
        player = side.roster.get(role)
        for champ, _, _ in (signature_champs(player, 15, side.year) if player else []):
            if champ not in taken:
                full[role] = champ
                taken.add(champ)
                break
    return full


def lineup(side: Side, comp: dict) -> list[tuple[str, str]]:
    return [(side.roster.get(r), comp[r]) for r in ROLES if r in comp]


def win_prob(a: Side, b: Side, a_blue: bool, comp_a: dict, comp_b: dict, meta_year=None) -> float:
    """A팀의 한 세트 승리 확률 (comp: 포지션 → 챔피언, 비운 포지션은 모델이 '보통 선수' 값으로 계산)."""
    if a.year is None:
        p, _ = predict(a.team, b.team, a_blue, lineup(a, comp_a), lineup(b, comp_b))
    else:
        p, _ = predict_era((a.team, a.year), (b.team, b.year), a_blue, lineup(a, comp_a), lineup(b, comp_b),
                           meta_year)
    return p


def projected(a: Side, b: Side, a_blue: bool, steps: list[dict], meta_year=None) -> tuple[float, float]:
    """(예상 승률, 확정 픽만 반영한 승률).

    예상 승률: 아직 고르지 않은 포지션은 각 선수가 남은 주력 챔피언을 고른다고 보고 계산.
    → 밴으로 상대 주력 챔피언을 막으면 상대의 '다음 선택'이 약해져 확률이 움직인다.
    """
    bd = board(steps)
    sa, sb = ("blue", "red") if a_blue else ("red", "blue")
    used = bd["used"]
    full_a = best_available(a, bd[sa]["picks"], used)
    full_b = best_available(b, bd[sb]["picks"], used | set(full_a.values()))
    return (win_prob(a, b, a_blue, full_a, full_b, meta_year),
            win_prob(a, b, a_blue, bd[sa]["picks"], bd[sb]["picks"], meta_year))


def timeline(a: Side, b: Side, a_blue: bool, steps: list[dict], meta_year=None) -> list[float]:
    """단계마다의 예상 승률 (0단계 = 밴픽 시작 전)."""
    return [projected(a, b, a_blue, steps[:i], meta_year)[0] for i in range(len(steps) + 1)]


def recommend(a: Side, b: Side, a_blue: bool, steps: list[dict], meta_year=None, top: int = 5) -> pd.DataFrame:
    """지금 차례에서 A팀 예상 승률을 기준으로 한 추천 (차례인 팀에 유리한 순).

    픽: 차례인 팀의 빈 포지션 선수 주력 챔피언 후보 / 밴: 상대 팀 선수들의 주력 챔피언 후보.
    """
    if len(steps) >= len(DRAFT_ORDER):
        return pd.DataFrame()
    side, action = DRAFT_ORDER[len(steps)]
    me_is_a = (side == "blue") == a_blue
    me, opp = (a, b) if me_is_a else (b, a)
    bd = board(steps)
    used = bd["used"]
    base, _ = projected(a, b, a_blue, steps, meta_year)
    cands = []
    if action == "pick":
        open_roles = [r for r in ROLES if r not in bd[side]["picks"]]
        for role in open_roles:
            player = me.roster.get(role)
            for champ, games, mastery in (signature_champs(player, 8, me.year) if player else []):
                if champ not in used:
                    cands.append((champ, role, player, games, mastery))
    else:
        opp_side = "red" if side == "blue" else "blue"
        open_roles = [r for r in ROLES if r not in bd[opp_side]["picks"]]
        for role in open_roles:
            player = opp.roster.get(role)
            for champ, games, mastery in (signature_champs(player, 5, opp.year) if player else []):
                if champ not in used:
                    cands.append((champ, role, player, games, mastery))
    rows, seen = [], set()
    for champ, role, player, games, mastery in cands:
        if champ in seen:
            continue
        seen.add(champ)
        step = {"side": side, "action": action, "champ": champ, "role": role if action == "pick" else None}
        p, _ = projected(a, b, a_blue, steps + [step], meta_year)
        gain = (p - base) if me_is_a else (base - p)          # 차례인 팀 입장의 변화
        rows.append({"champ": champ, "role": role, "player": player, "games": games, "mastery": mastery,
                     "gain": gain, "p_a": p})
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values("gain", ascending=False).head(top).reset_index(drop=True)


def references(steps: list[dict], a_blue: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    """현재 픽 기준 참고 기록: (맞라인 상대 전적, 듀오 함께한 전적). 전체 기간 누적."""
    lane, duo = reference_tables()
    bd = board(steps)
    sa, sb = ("blue", "red") if a_blue else ("red", "blue")
    pa, pb = bd[sa]["picks"], bd[sb]["picks"]
    lanes = []
    for r in ROLES:
        if r in pa and r in pb:
            w, n = lane.get((r, pa[r], pb[r]), (0, 0))
            lanes.append({"role": r, "a": pa[r], "b": pb[r], "w": w, "n": n})
    duos = []
    for team, picks in (("A", pa), ("B", pb)):
        for r1, r2 in DUOS:
            if r1 in picks and r2 in picks:
                w, n = duo.get((r1, picks[r1], r2, picks[r2]), (0, 0))
                duos.append({"team": team, "r1": r1, "c1": picks[r1], "r2": r2, "c2": picks[r2], "w": w, "n": n})
    return pd.DataFrame(lanes), pd.DataFrame(duos)


def era_champs(year: int | None) -> set:
    """그 시대(그해 말까지) 프로 경기에 나온 챔피언. 현재 팀이면 전체."""
    if year is None:
        return set(first_year())
    return {c for c, y in first_year().items() if y <= year}


def model_ready() -> None:
    final_model()


# ---------------------------------------------------------------- 챔피언 고르기 격자 (컴포넌트)
_GRID = None
ROLE_FILTER = [("all", "전체"), ("Top", "탑"), ("Jungle", "정글"), ("Mid", "미드"), ("Bot", "원딜"), ("Support", "서포터")]


def champion_grid(items: list[dict], key: str, hint: str = ""):
    """챔피언 아이콘 격자. items: [{id, name, icon, roles, state, note}] (state: ok / dim / used).

    검색어·포지션 필터는 브라우저 안에서만 바뀌어 입력할 때마다 앱이 다시 실행되지 않는다.
    누른 챔피언 id를 돌려준다 (누르지 않았으면 None). used 상태는 누를 수 없다.
    """
    global _GRID
    if _GRID is None:
        _GRID = st.components.v2.component(
            "lck_champion_grid",
            css="""
            .cg-bar { display:flex; gap:6px; flex-wrap:wrap; align-items:center; margin-bottom:8px; }
            .cg-bar input { flex:1; min-width:160px; padding:6px 10px; border:1px solid #d0d5dd; border-radius:8px; font-size:14px; }
            .cg-bar button { border:1px solid #d0d5dd; background:#fff; border-radius:16px; padding:4px 12px; font-size:13px; cursor:pointer; }
            .cg-bar button.on { background:#C89B3C; border-color:#C89B3C; color:#fff; }
            .cg-hint { font-size:12.5px; color:#667085; margin:0 0 6px; }
            .cg { display:grid; grid-template-columns:repeat(auto-fill, minmax(64px, 1fr)); gap:6px; max-height:360px; overflow-y:auto; padding:2px; }
            .cg div { text-align:center; cursor:pointer; border-radius:8px; padding:3px 0; font-size:11px; line-height:1.2; }
            .cg div:hover { background:rgba(200,155,60,0.15); }
            .cg img { width:46px; height:46px; border-radius:6px; display:block; margin:0 auto 2px; }
            .cg div.dim img { filter:grayscale(1); opacity:0.55; }
            .cg div.dim { color:#98a2b3; }
            .cg div.used { cursor:not-allowed; } .cg div.used:hover { background:none; }
            .cg div.used img { filter:grayscale(1); opacity:0.2; }
            .cg div.used span { text-decoration:line-through; color:#c0c4cc; }
            """,
            js="""
            export default function({ data, setTriggerValue, parentElement }) {
                let root = parentElement.querySelector('.cg-root');
                if (!root) {
                    root = document.createElement('div'); root.className = 'cg-root';
                    root.innerHTML = '<div class="cg-bar"><input type="search" placeholder="챔피언 검색 (한글·영문)"></div><p class="cg-hint"></p><div class="cg"></div>';
                    parentElement.appendChild(root);
                    root.dataset.role = 'all';
                    root.querySelector('input').addEventListener('input', () => draw(root));
                }
                root._data = data;
                const bar = root.querySelector('.cg-bar');
                if (!bar.querySelector('button')) {
                    data.roles.forEach(([k, label]) => {
                        const b = document.createElement('button'); b.textContent = label; b.dataset.k = k;
                        b.onclick = () => { root.dataset.role = k; draw(root); };
                        bar.appendChild(b);
                    });
                }
                root._click = (id) => setTriggerValue('clicked', id);
                root.querySelector('.cg-hint').textContent = data.hint || '';
                draw(root);
            }
            function draw(root) {
                const data = root._data, q = root.querySelector('input').value.trim().toLowerCase(), role = root.dataset.role;
                root.querySelectorAll('.cg-bar button').forEach(b => b.classList.toggle('on', b.dataset.k === role));
                const grid = root.querySelector('.cg'); grid.innerHTML = '';
                data.items.forEach(it => {
                    if (q && !(it.name.toLowerCase().includes(q) || it.id.toLowerCase().includes(q))) return;
                    if (role !== 'all' && !it.roles.includes(role)) return;
                    const d = document.createElement('div'); d.className = it.state; d.title = it.note || it.name;
                    d.innerHTML = `<img src="${it.icon}" alt=""><span>${it.name}</span>`;
                    if (it.state !== 'used') d.onclick = () => root._click(it.id);
                    grid.appendChild(d);
                });
            }""")
    result = _GRID(data={"items": items, "roles": ROLE_FILTER, "hint": hint}, key=key,
                   on_clicked_change=lambda: None)
    return getattr(result, "clicked", None)
