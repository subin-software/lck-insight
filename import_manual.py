"""직접 채운 엑셀(직접_채울_데이터_목록_v2.xlsx)의 MVP·POG·한글 닉네임을 앱 데이터로 옮긴다.

- 'MVP 빈 경기' 시트 → data/manual_mvp.csv (match_id, kind, game_in_match, game_id, player)
    · kind=MVP : POM/POS (매치 MVP)   · kind=POG : 세트별 POG (세트 순서대로)
    · 이름은 그 경기에 실제로 뛴 선수 이름(대소문자·동명이인 괄호 포함)으로 맞춘다
- '한글 닉네임 없음' 시트 → data/nickname_ko.json 에 추가 (기존 값은 덮어쓰지 않음)
- 결승_MVP_빈칸_목록.xlsx (있으면) → 결승 MVP도 kind=MVP 로 함께 저장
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

    # (시트, MVP 입력 열, POG 입력 열) 목록: 일반 MVP 빈 경기 + 결승 MVP 빈칸
    jobs = [(mvp_sheet, next(c for c in mvp_sheet.columns if "POM" in str(c)),
             next(c for c in mvp_sheet.columns if "POG" in str(c) and "입력" in str(c)))]
    if finals.exists():
        fs = pd.read_excel(finals, sheet_name=0)
        jobs.append((fs, next(c for c in fs.columns if "입력" in str(c) and "MVP" in str(c)), None))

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

            if pd.notna(row[col_mvp]) and str(row[col_mvp]).strip():
                rows.append({"match_id": mid, "kind": "MVP", "game_in_match": None, "game_id": None,
                             "player": resolve(str(row[col_mvp]))})
            if col_pog is not None and pd.notna(row[col_pog]) and str(row[col_pog]).strip():
                sets = games[games["match_id"] == mid].sort_values("game_in_match")
                for i, n in enumerate([x for x in str(row[col_pog]).split(",") if x.strip()]):
                    g = sets.iloc[i] if i < len(sets) else None
                    rows.append({"match_id": mid, "kind": "POG", "game_in_match": i + 1,
                                 "game_id": g["game_id"] if g is not None else None, "player": resolve(n)})
    out = pd.DataFrame(rows, columns=["match_id", "kind", "game_in_match", "game_id", "player"])
    out = out.drop_duplicates(subset=["match_id", "kind", "game_in_match"], keep="last")
    out["game_in_match"] = out["game_in_match"].astype("Int64")
    out.to_csv(DATA_DIR / "manual_mvp.csv", index=False, encoding="utf-8")
    print(f"manual_mvp.csv: MVP {int((out['kind'] == 'MVP').sum())}경기, "
          f"POG {out.loc[out['kind'] == 'POG', 'match_id'].nunique()}경기 ({int((out['kind'] == 'POG').sum())}세트)")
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
