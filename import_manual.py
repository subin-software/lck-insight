"""직접 채운 엑셀(직접_채울_데이터_목록_v2.xlsx)의 MVP·POG·한글 닉네임을 앱 데이터로 옮긴다.

- 'MVP 빈 경기' 시트 → data/manual_mvp.csv (match_id, kind, game_in_match, game_id, player)
    · kind=MVP : POM/POS (매치 MVP)   · kind=POG : 세트별 POG (세트 순서대로)
    · 이름은 그 경기에 실제로 뛴 선수 이름(대소문자·동명이인 괄호 포함)으로 맞춘다
- '한글 닉네임 없음' 시트 → data/nickname_ko.json 에 추가 (기존 값은 덮어쓰지 않음)
- 결승_MVP_빈칸_목록.xlsx (있으면) → 결승 MVP도 kind=MVP 로 함께 저장
- MVP_빈칸_세트POG_일부만_목록.xlsx, MVP있음_세트POG_일부만_목록.xlsx (있으면, 첫 줄은 안내 문구) → 입력 칸('MVP 입력' 또는 '세트별 POG 입력')을
  1세트부터 순서대로 쓴 세트별 POG로 읽어 kind=POG 로 저장. 이 경기들은 Leaguepedia의 일부 POG 대신 입력값을 쓴다
  'POG 선정 안함'이라고 적으면 kind=NONE 으로 저장 → 앱에서 그 경기의 세트 POG를 비운다 (매치 MVP·결승 MVP는 유지)
    · 경기 결과·대회 정보(결승 카드·MVP 순위)·선수 커리어(결승 MVP 경력)는 모두 일정의 MVP를 읽으므로 한 번에 반영된다

사용: python import_manual.py [엑셀 경로] [결승 MVP 엑셀 경로]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).parent / "data"
DEFAULT_XLSX = Path(__file__).parent.parent / "직접_채울_데이터_목록_v2.xlsx"
DEFAULT_FINALS = Path(__file__).parent.parent / "결승_MVP_빈칸_목록.xlsx"
DEFAULT_PARTIAL = Path(__file__).parent.parent / "MVP_빈칸_세트POG_일부만_목록.xlsx"   # 세트 POG가 일부만 있는 경기
DEFAULT_PARTIAL_MVP = Path(__file__).parent.parent / "MVP있음_세트POG_일부만_목록.xlsx"   # 매치 MVP는 있고 세트 POG가 일부만


def base(name: str) -> str:
    return str(name).split(" (")[0].strip().lower()


def main(xlsx: Path, finals: Path) -> None:
    sheets = pd.read_excel(xlsx, sheet_name=None)
    mvp_sheet = next(d for d in sheets.values() if any("match_id" in str(c) for c in d.columns))
    nick_sheet = next(d for d in sheets.values() if any("한글 닉네임" in str(c) for c in d.columns))

    games = pd.read_csv(DATA_DIR / "games.csv", low_memory=False)
    players = pd.concat([pd.read_csv(DATA_DIR / f, low_memory=False) for f in ("players.csv", "players_foreign.csv")])
    gp = players.merge(games[["game_id", "match_id"]], on="game_id")
    roster = {mid: {base(p): p for p in g["player"]} for mid, g in gp.groupby("match_id")}
    team_in_game = {(gid, base(p)): t for gid, p, t in gp[["game_id", "player", "team"]].itertuples(index=False)}
    lp_pog = pd.read_csv(DATA_DIR / "game_mvp.csv").dropna(subset=["pog"]).set_index("game_id")["pog"].to_dict()
    warnings: list[str] = []

    # (시트, MVP 입력 열, POG 입력 열) 목록: 일반 MVP 빈 경기 + 결승 MVP 빈칸
    jobs = [(mvp_sheet, next(c for c in mvp_sheet.columns if "POM" in str(c)),
             next(c for c in mvp_sheet.columns if "POG" in str(c) and "입력" in str(c)))]
    if finals.exists():
        fs = pd.read_excel(finals, sheet_name=0)
        jobs.append((fs, next(c for c in fs.columns if "입력" in str(c) and "MVP" in str(c)), None))
    for path in (DEFAULT_PARTIAL, DEFAULT_PARTIAL_MVP):
        if path.exists():
            ps = pd.read_excel(path, sheet_name=0, header=1)
            jobs.append((ps, None, next(c for c in ps.columns if "입력" in str(c))))   # 세트 순서대로 쓴 POG

    rows, unknown = [], []
    for sheet, col_mvp, col_pog in jobs:
        col_id = next(c for c in sheet.columns if "match_id" in str(c))
        for _, row in sheet.iterrows():
            mid = row[col_id]
            names_in_match = roster.get(mid, {})

            def resolve(n: str) -> str:
                n = n.strip()
                hit = names_in_match.get(base(n))
                if hit is None:
                    unknown.append((mid, n))
                return hit or n

            if col_mvp is not None and pd.notna(row[col_mvp]) and str(row[col_mvp]).strip():
                rows.append({"match_id": mid, "kind": "MVP", "game_in_match": None, "game_id": None,
                             "player": resolve(str(row[col_mvp]))})
            if col_pog is not None and pd.notna(row[col_pog]) and str(row[col_pog]).strip():
                sets = games[games["match_id"] == mid].sort_values("game_in_match")
                text = str(row[col_pog]).replace("，", ",").replace("、", ",")
                if "선정안" in text.replace(" ", ""):        # 'POG 선정 안함': 그 경기의 세트 POG를 비운다
                    rows.append({"match_id": mid, "kind": "NONE", "game_in_match": None, "game_id": None,
                                 "player": None})
                    continue
                names = [x.strip() for x in text.split(",") if x.strip()]
                if len(names) != len(sets):
                    warnings.append(f"세트 수({len(sets)})와 입력한 이름 수({len(names)})가 다름  [{mid}]")
                for i, n in enumerate(names):
                    g = sets.iloc[i] if i < len(sets) else None
                    player = resolve(n)
                    if g is not None:
                        old = lp_pog.get(g["game_id"])
                        if old is not None and base(old) != base(player):
                            warnings.append(f"{i + 1}세트: 입력 {player} ↔ Leaguepedia {old}  [{mid}]")
                        team = team_in_game.get((g["game_id"], base(player)))
                        if team is not None and team != g["win_team"]:
                            warnings.append(f"{i + 1}세트: {player}({team})는 그 세트 진 팀 선수  [{mid}]")
                    rows.append({"match_id": mid, "kind": "POG", "game_in_match": i + 1,
                                 "game_id": g["game_id"] if g is not None else None, "player": player})
    out = pd.DataFrame(rows, columns=["match_id", "kind", "game_in_match", "game_id", "player"])
    out = out.drop_duplicates(subset=["match_id", "kind", "game_in_match"], keep="last")
    out["game_in_match"] = out["game_in_match"].astype("Int64")
    out.to_csv(DATA_DIR / "manual_mvp.csv", index=False, encoding="utf-8")
    print(f"manual_mvp.csv: MVP {int((out['kind'] == 'MVP').sum())}경기, "
          f"POG {out.loc[out['kind'] == 'POG', 'match_id'].nunique()}경기 ({int((out['kind'] == 'POG').sum())}세트), "
          f"선정 안함 {int((out['kind'] == 'NONE').sum())}경기")
    for w in warnings:
        print(f"  확인 필요: {w}")
    for mid, n in unknown:
        print(f"  경기 기록에서 못 찾은 이름 (입력값 그대로 사용): {n}  [{mid}]")

    # 한글 닉네임
    path = DATA_DIR / "nickname_ko.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    have = {k.lower() for k in data}
    col_nick = next(c for c in nick_sheet.columns if "한글 닉네임" in str(c))
    added = 0
    for _, row in nick_sheet.iterrows():
        key, val = str(row.iloc[0]).strip(), row[col_nick]
        if isinstance(val, str) and val.strip() and key.lower() not in have:
            data[key] = val.strip()
            added += 1
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"nickname_ko.json: {added}명 추가 (총 {len(data) - 1}명)")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_XLSX,
         Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_FINALS)
