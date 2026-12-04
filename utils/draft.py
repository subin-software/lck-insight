"""밴픽 시뮬레이터: 공식 밴픽 순서, 예상 승률 계산, 추천 픽·밴, 참고 기록(맞라인 상성·듀오).

승률은 승부 예측 모델(utils/model.py)로만 계산한다. 맞라인 상성·듀오 시너지는 모델에 넣어 시험했지만
무작위 대조군보다 나아지지 않아 채택하지 않았고, 여기서는 '참고 기록'(전체 기간 누적 전적)으로만 보여 준다.
"""
from __future__ import annotations

import itertools
import math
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


@st.cache_data
def player_champ_games() -> dict:
    """(선수, 챔피언) → 그 선수가 그 챔피언으로 뛴 경기 수 (모든 리그)."""
    return load_players().groupby(["player", "champion"]).size().to_dict()


def role_fit(team: Side, champ: str, role: str) -> float:
    """챔피언을 그 포지션에 놓았을 때의 자연스러움 (클수록 자연스러움).

    챔피언의 프로 경기 포지션 비율(로그)에, 그 포지션 선수가 그 챔피언을 써 본 경기 수를 더한다.
    → 카밀(탑 70%, 서포터 5%)도 서포터 선수가 카밀을 많이 썼으면 서포터로 간다.
    """
    share = role_shares().get((champ, role), 0.0)
    games = player_champ_games().get((team.roster.get(role), champ), 0)
    return math.log(share + 0.001) + 0.5 * math.log1p(games)


def assign_roles(team: Side, picks: list[tuple[str, str | None]]) -> list[str]:
    """한 팀의 픽 [(챔피언, 고정 포지션 또는 None)] → 각 픽의 포지션.

    실제 대회처럼 여러 포지션이 가능한 챔피언(플렉스 픽)이 있으므로, 픽할 때마다 그 팀의 챔피언 전체를
    다시 배치해 role_fit 합이 가장 큰 조합을 고른다. 사용자가 지정한(고정) 포지션은 그대로 둔다.
    """
    fixed = {i: r for i, (_, r) in enumerate(picks) if r}
    free = [i for i in range(len(picks)) if i not in fixed]
    roles = [r for r in ROLES if r not in fixed.values()]
    best, best_score = None, -math.inf
    for perm in itertools.permutations(roles, len(free)):       # 최대 5! = 120가지
        score = sum(role_fit(team, picks[i][0], r) for i, r in zip(free, perm))
        if score > best_score + 1e-9:
            best, best_score = perm, score
    out = [fixed.get(i) for i in range(len(picks))]
    for i, r in zip(free, best or []):
        out[i] = r
    return out


def reassign(steps: list[dict], side: str, team: Side) -> None:
    """그 진영의 픽 포지션을 다시 배치한다 (steps를 그 자리에서 고침). 'pin'이 있는 픽은 고정."""
    idx = [k for k, s in enumerate(steps) if s["side"] == side and s["action"] == "pick"]
    roles = assign_roles(team, [(steps[k]["champ"], steps[k]["role"] if steps[k].get("pin") else None) for k in idx])
    for k, r in zip(idx, roles):
        steps[k]["role"] = r


def move_pick(steps: list[dict], side: str, src: str, dst: str) -> None:
    """그 진영에서 src 포지션의 픽을 dst로 옮긴다 (dst에 픽이 있으면 서로 바꿈). 둘 다 고정된다."""
    for s in steps:
        if s["side"] == side and s["action"] == "pick":
            if s["role"] == src:
                s["role"], s["pin"] = dst, True
            elif s["role"] == dst:
                s["role"], s["pin"] = src, True


def auto_role(champ: str, open_roles: list[str]) -> str:
    """챔피언을 가장 많이 쓰인 포지션 중 아직 비어 있는 곳에 배정한다."""
    for r in champion_roles().get(champ, []):
        if r in open_roles:
            return r
    return open_roles[0]


# ---------------------------------------------------------------- 규칙 기반 보정 (모델 밖)
# 프로 경기에서는 오프롤·오프메타 픽이 준비된 전략일 때만 나와 실제 승률이 오히려 50%를 조금 넘는다
# (포지션 비율 5% 미만 1,383건 52.4%, 최근 1년 0판 472건 52.1%). 그래서 모델은 이런 픽을 벌할 수 없고,
# 준비 없이 아무 챔피언이나 고를 수 있는 시뮬레이터에서만 규칙으로 승률을 깎는다. 크기는 판단으로 정한 값.
ROLE_MIN_SHARE = 0.05      # 그 포지션 출전 비율이 이보다 낮으면 "포지션 불일치"
ROLE_PENALTY = 0.5         # 로짓 감소량: 50% 근처에서 약 -12%p
META_PENALTY = 0.2         # 로짓 감소량: 50% 근처에서 약 -5%p
FLAG_KO = {"role": "포지션 불일치", "meta": "메타 밖"}


@st.cache_data
def role_shares() -> dict:
    """(챔피언, 포지션) → 그 챔피언 프로 출전 중 그 포지션 비율 (전체 기간 LCK·국제전)."""
    p = load_players()
    p = p[p["scope"].isin(["LCK", "INTL"])]
    return p.groupby("champion")["role"].value_counts(normalize=True).to_dict()


@st.cache_data
def year_champs() -> dict[int, set]:
    """연도 → 그해 프로 경기(LCK·국제전)에 나온 챔피언."""
    p = load_players()
    p = p[p["scope"].isin(["LCK", "INTL"])]
    return {int(y): set(d["champion"]) for y, d in p.groupby(p["datetime_kst"].dt.year)}


def meta_year_of(side: Side, meta_year=None) -> int:
    """그 팀의 챔피언을 평가할 메타 연도 (현재 팀이면 데이터의 마지막 연도)."""
    return meta_year if meta_year is not None else (side.year if side.year is not None else max(year_champs()))


def pick_flags(champ: str, role: str, year: int) -> list[str]:
    """그 픽의 문제: 'role'(그 포지션에서 거의 안 쓰임), 'meta'(그해·전년도 프로 경기에 안 나옴)."""
    flags = []
    if role_shares().get((champ, role), 0.0) < ROLE_MIN_SHARE:
        flags.append("role")
    yc = year_champs()
    if champ not in yc.get(year, set()) | yc.get(year - 1, set()):
        flags.append("meta")
    return flags


def penalty(picks: dict, year: int) -> float:
    """확정된 픽들의 로짓 감소량 합."""
    total = 0.0
    for role, champ in picks.items():
        f = pick_flags(champ, role, year)
        total += ROLE_PENALTY * ("role" in f) + META_PENALTY * ("meta" in f)
    return total


def adjust(p: float, pen_a: float, pen_b: float) -> float:
    """A팀 승률 p에 두 팀의 보정을 로짓으로 반영."""
    if not pen_a and not pen_b:
        return p
    p = min(max(p, 1e-6), 1 - 1e-6)
    z = math.log(p / (1 - p)) - pen_a + pen_b
    return 1 / (1 + math.exp(-z))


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
    pen_a = penalty(bd[sa]["picks"], meta_year_of(a, meta_year))   # 규칙 보정은 실제로 고른 픽에만
    pen_b = penalty(bd[sb]["picks"], meta_year_of(b, meta_year))
    return (adjust(win_prob(a, b, a_blue, full_a, full_b, meta_year), pen_a, pen_b),
            adjust(win_prob(a, b, a_blue, bd[sa]["picks"], bd[sb]["picks"], meta_year), pen_a, pen_b))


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


# ---------------------------------------------------------------- 밴픽 화면 (컴포넌트)
_BOARD = None
ROLE_FILTER = [("all", "전체"), ("Top", "탑"), ("Jungle", "정글"), ("Mid", "미드"), ("Bot", "원딜"), ("Support", "서포터")]

_BOARD_CSS = """
.db { display:grid; grid-template-columns:minmax(200px,240px) 1fr minmax(200px,240px); gap:10px; align-items:start; }
@media (max-width: 900px) { .db { grid-template-columns:1fr; } }
.db-side { border:1px solid rgba(128,128,128,0.25); border-radius:10px; padding:8px 10px; background:#fff; }
.db-side.blue { border-top:4px solid #3B82F6; } .db-side.red { border-top:4px solid #EF4444; }
.db-head { display:flex; align-items:center; gap:6px; font-weight:700; font-size:14px; min-height:34px; }
.db-head img { width:28px; height:28px; object-fit:contain; }
.db-head .tag { margin-left:auto; font-size:12px; font-weight:600; }
.db-side.blue .tag { color:#3B82F6; } .db-side.red .tag { color:#EF4444; }
.db-side.red .db-head { flex-direction:row-reverse; } .db-side.red .db-head .tag { margin-left:0; margin-right:auto; }
.db-lbl { font-size:11px; color:#667085; margin:6px 0 3px; }
.db-bans { display:flex; gap:4px; } .db-side.red .db-bans { flex-direction:row-reverse; }
.slot { box-sizing:border-box; flex:none; border-radius:6px; border:1px dashed #d0d5dd; background:#f8f9fb; overflow:hidden; display:block; }
.slot img { width:100%; height:100%; display:block; object-fit:cover; }
.slot.ban { width:34px; height:34px; } .slot.ban img { filter:grayscale(1); opacity:0.6; }
.slot.filled { border:1px solid transparent; background:none; }
.slot.now { border:2px solid #C89B3C; background:rgba(200,155,60,0.12); animation:db-pulse 1.2s ease-in-out infinite; }
@keyframes db-pulse { 50% { box-shadow:0 0 0 3px rgba(200,155,60,0.35); } }
.db-pick { display:flex; align-items:center; gap:8px; padding:5px 4px; border-top:1px solid rgba(128,128,128,0.15); border-radius:6px; }
.db-side.red .db-pick { flex-direction:row-reverse; text-align:right; }
.db-pick .slot { width:46px; height:46px; }
.db-pick .who { line-height:1.25; min-width:0; }
.db-pick .role { font-size:11px; color:#667085; } .db-pick .player { font-size:13px; }
.db-pick .champ { font-size:13px; font-weight:700; } .db-pick .champ.empty { font-weight:400; color:#98a2b3; }
.db-pick .warn { font-size:11px; color:#dc2626; font-weight:600; }
.db-pick .slot.bad { border:2px solid #dc2626; }
.db-pick.can { cursor:pointer; } .db-pick.can:hover { background:rgba(200,155,60,0.10); }
.db-pick.sel { background:rgba(200,155,60,0.18); }
.db-pick.sw { background:rgba(59,130,246,0.12); outline:2px solid #3B82F6; }
.db-mid { min-width:0; }
.db-prob { margin-bottom:8px; }
.db-prob .nums { display:flex; justify-content:space-between; font-size:13px; font-weight:700; }
.db-prob .nums .b { color:#3B82F6; } .db-prob .nums .r { color:#EF4444; }
.db-prob .bar { display:flex; height:10px; border-radius:5px; overflow:hidden; margin-top:3px; }
.db-prob .bar span:first-child { background:#3B82F6; } .db-prob .bar span:last-child { background:#EF4444; }
.db-status { font-size:13.5px; margin:0 0 6px; } .db-status b.blue { color:#3B82F6; } .db-status b.red { color:#EF4444; }
.db-rec { border:1px solid rgba(200,155,60,0.45); background:rgba(200,155,60,0.06); border-radius:8px; padding:6px 8px; margin-bottom:8px; }
.db-rec .t { font-size:12px; color:#667085; margin-bottom:4px; } .db-rec .t b { color:#1f2933; }
.db-rec .list { display:flex; gap:6px; flex-wrap:wrap; }
.db-rec .c { display:flex; align-items:center; gap:6px; border:1px solid #e4d3a8; background:#fff; border-radius:8px; padding:3px 8px 3px 3px; cursor:pointer; font-size:12px; line-height:1.2; }
.db-rec .c:hover { border-color:#C89B3C; background:rgba(200,155,60,0.15); }
.db-rec .c img { width:34px; height:34px; border-radius:5px; display:block; }
.db-rec .c .g { color:#16a34a; font-weight:700; } .db-rec .c .g.neg { color:#dc2626; }
.db-rec .c .sub { color:#667085; font-size:11px; }
.cg-bar { display:flex; gap:5px; flex-wrap:wrap; align-items:center; margin-bottom:6px; }
.cg-bar input { flex:1; min-width:140px; padding:5px 10px; border:1px solid #d0d5dd; border-radius:8px; font-size:13px; }
.cg-bar button { border:1px solid #d0d5dd; background:#fff; border-radius:16px; padding:3px 10px; font-size:12.5px; cursor:pointer; }
.cg-bar button.on { background:#C89B3C; border-color:#C89B3C; color:#fff; }
.cg-hint { font-size:12px; color:#667085; margin:0 0 4px; }
.cg { display:grid; grid-template-columns:repeat(auto-fill, minmax(60px, 1fr)); gap:4px; max-height:300px; overflow-y:auto; padding:2px; }
.cg div { text-align:center; cursor:pointer; border-radius:8px; padding:3px 0; font-size:11px; line-height:1.2; }
.cg div:hover { background:rgba(200,155,60,0.15); }
.cg img { width:44px; height:44px; border-radius:6px; display:block; margin:0 auto 2px; }
.cg div.dim img { filter:grayscale(1); opacity:0.55; } .cg div.dim { color:#98a2b3; }
.cg div.used { cursor:not-allowed; } .cg div.used:hover { background:none; }
.cg div.used img { filter:grayscale(1); opacity:0.2; } .cg div.used span { text-decoration:line-through; color:#c0c4cc; }
.cg-done { grid-column:1/-1; padding:30px 10px; text-align:center; color:#667085; font-size:14px; }
"""

_BOARD_JS = """
export default function({ data, setTriggerValue, parentElement }) {
    let root = parentElement.querySelector('.db');
    if (!root) {
        root = document.createElement('div'); root.className = 'db';
        root.innerHTML = '<div class="db-side blue"></div><div class="db-mid"><div class="db-top"></div>'
            + '<div class="cg-bar"><input type="search" placeholder="챔피언 검색"></div>'
            + '<p class="cg-hint"></p><div class="cg"></div></div><div class="db-side red"></div>';
        parentElement.appendChild(root);
        root.dataset.role = 'all';
        root.querySelector('input').addEventListener('input', () => drawGrid(root));
        const bar = root.querySelector('.cg-bar');
        data.roles.forEach(([k, label]) => {
            const b = document.createElement('button'); b.textContent = label; b.dataset.k = k;
            b.onclick = () => { root.dataset.role = k; drawGrid(root); };
            bar.appendChild(b);
        });
    }
    if (root.dataset.step !== String(data.step) || root.dataset.ver !== String(data.ver)) {
        root.dataset.step = String(data.step); root.dataset.ver = String(data.ver); root.dataset.sel = ''; root.dataset.swap = '';
    }
    root._data = data;
    root._send = (id, role) => setTriggerValue('clicked', [data.step, id, role || ''].join('|'));
    root._move = (side, a, b) => setTriggerValue('moved', [data.ver, side, a, b].join('|'));
    drawAll(root);
}
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function drawAll(root) { drawSide(root, 'blue'); drawSide(root, 'red'); drawTop(root); drawGrid(root); }
function drawSide(root, key) {
    const d = root._data, t = d[key], a = d.active, el = root.querySelector('.db-side.' + key);
    const nowBan = a && a.side === key && a.action === 'ban' ? t.bans.findIndex(x => !x) : -1;
    let h = `<div class="db-head">${t.logo ? `<img src="${esc(t.logo)}">` : ''}<span>${esc(t.label)}</span><span class="tag">${esc(t.side_ko)}</span></div>`;
    h += '<div class="db-lbl">밴</div><div class="db-bans">';
    t.bans.forEach((c, i) => {
        h += c ? `<span class="slot ban filled" title="${esc(c.name)}"><img src="${esc(c.icon)}"></span>`
               : `<span class="slot ban${i === nowBan ? ' now' : ''}"></span>`;
    });
    h += '</div><div class="db-lbl">픽</div>';
    const picking = a && a.side === key && a.action === 'pick';
    const sel = root.dataset.sel;
    const [swSide, swRole] = (root.dataset.swap || ':').split(':');
    const swapping = swSide === key;
    t.picks.forEach(p => {
        const can = picking && !p.champ && !swapping;
        const now = can && (sel ? sel === p.role : false);
        const movable = !!p.champ || swapping;
        const tip = swapping ? (swRole === p.role ? '다시 누르면 취소' : '눌러서 선택한 챔피언과 자리 바꾸기')
                  : p.champ ? '눌러서 고른 뒤 같은 팀의 다른 칸을 누르면 포지션을 바꿉니다'
                  : can ? '눌러서 이번 픽의 포지션으로 지정 (다시 누르면 자동)' : '';
        h += `<div class="db-pick${can || movable ? ' can' : ''}${now ? ' sel' : ''}${swapping && swRole === p.role ? ' sw' : ''}" data-role="${esc(p.role)}" data-has="${p.champ ? 1 : 0}"`
           + (tip ? ` title="${tip}"` : '') + '>'
           + (p.champ ? `<span class="slot filled${p.warn ? ' bad' : ''}"${p.warn ? ` title="${esc(p.warn_note)}"` : ''}><img src="${esc(p.champ.icon)}"></span>` : `<span class="slot${can && (!sel || now) ? ' now' : ''}"></span>`)
           + `<div class="who"><div class="role">${esc(p.role_ko)} · <span class="player">${esc(p.player)}</span></div>`
           + (p.champ ? `<div class="champ">${esc(p.champ.name)}</div>` + (p.warn ? `<div class="warn" title="${esc(p.warn_note)}">⚠ ${esc(p.warn)}</div>` : '') : `<div class="champ empty">${can ? (now ? '이 포지션에 픽' : '선택 전') : '선택 전'}</div>`)
           + '</div></div>';
    });
    el.innerHTML = h;
    el.querySelectorAll('.db-pick.can').forEach(row => row.onclick = () => {
        const r = row.dataset.role, [ss, sr] = (root.dataset.swap || ':').split(':');
        if (ss === key) {                                   // 자리 바꾸기: 두 번째로 누른 칸
            root.dataset.swap = '';
            if (sr !== r) { root._move(key, sr, r); return; }
        } else if (row.dataset.has === '1') {               // 픽한 챔피언을 누르면 자리 바꾸기 시작
            root.dataset.swap = key + ':' + r; root.dataset.sel = '';
        } else {                                            // 빈칸: 이번 픽 포지션 지정
            root.dataset.sel = root.dataset.sel === r ? '' : r;
        }
        drawAll(root);
    });
}
function drawTop(root) {
    const d = root._data, el = root.querySelector('.db-top'), pb = d.prob.blue;
    let h = `<div class="db-prob"><div class="nums"><span class="b">블루 ${(pb * 100).toFixed(1)}%</span>`
          + `<span style="font-weight:400;color:#667085;font-size:12px">예상 세트 승률</span>`
          + `<span class="r">${((1 - pb) * 100).toFixed(1)}% 레드</span></div>`
          + `<div class="bar"><span style="width:${pb * 100}%"></span><span style="width:${(1 - pb) * 100}%"></span></div></div>`;
    h += `<p class="db-status">${d.status}</p>`;
    if (d.recs && d.recs.length) {
        h += `<div class="db-rec"><div class="t">💡 <b>${esc(d.rec_title)}</b> · 누르면 바로 ${d.active.action === 'ban' ? '밴' : '픽'}합니다</div><div class="list">`;
        d.recs.forEach((r, i) => {
            h += `<div class="c" data-i="${i}" title="${esc(r.note)}"><img src="${esc(r.icon)}"><div><div><b>${esc(r.name)}</b> `
               + `<span class="g${r.gain < 0 ? ' neg' : ''}">${r.gain >= 0 ? '+' : ''}${r.gain.toFixed(1)}%p</span></div>`
               + `<div class="sub">${esc(r.sub)}</div></div></div>`;
        });
        h += '</div></div>';
    }
    el.innerHTML = h;
    el.querySelectorAll('.db-rec .c').forEach(c => c.onclick = () => {
        const r = d.recs[+c.dataset.i]; root._send(r.id, d.active.action === 'pick' ? root.dataset.sel : '');
    });
}
function drawGrid(root) {
    const d = root._data, grid = root.querySelector('.cg');
    root.querySelector('.cg-hint').textContent = d.hint || '';
    const q = root.querySelector('input').value.trim().toLowerCase(), role = root.dataset.role;
    root.querySelectorAll('.cg-bar button').forEach(b => b.classList.toggle('on', b.dataset.k === role));
    grid.innerHTML = '';
    root.querySelector('.cg-bar').style.display = d.active ? '' : 'none';
    if (!d.active) { grid.innerHTML = '<div class="cg-done">밴픽이 끝났습니다. 아래에서 단계별 승률 변화와 참고 기록을 확인하세요.</div>'; return; }
    d.items.forEach(it => {
        if (q && !(it.name.toLowerCase().includes(q) || it.id.toLowerCase().includes(q))) return;
        if (role !== 'all' && !it.roles.includes(role)) return;
        const e = document.createElement('div'); e.className = it.state; e.title = it.note || it.name;
        e.innerHTML = `<img src="${esc(it.icon)}" alt=""><span>${esc(it.name)}</span>`;
        if (it.state !== 'used') e.onclick = () => root._send(it.id, root.dataset.sel);
        grid.appendChild(e);
    });
}
"""


def draft_board(data: dict, key: str):
    """밴픽 화면 전체(블루 팀 | 예상 승률·추천·챔피언 고르기 | 레드 팀)를 한 컴포넌트로 그린다.

    검색어·포지션 필터·픽 포지션 지정은 브라우저 안에서만 바뀌어 앱이 다시 실행되지 않는다.
    (clicked, moved)를 돌려준다. clicked: 챔피언(격자 또는 추천)을 누르면 "단계|챔피언|지정한 포지션",
    moved: 픽한 챔피언의 자리를 바꾸면 "판 번호|진영|원래 포지션|옮길 포지션" (없으면 None).
    """
    global _BOARD
    if _BOARD is None:
        _BOARD = st.components.v2.component("lck_draft_board", css=_BOARD_CSS, js=_BOARD_JS)
    result = _BOARD(data={**data, "roles": ROLE_FILTER}, key=key, on_clicked_change=lambda: None,
                    on_moved_change=lambda: None)
    return getattr(result, "clicked", None), getattr(result, "moved", None)
