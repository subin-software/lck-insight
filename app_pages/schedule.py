"""📅 경기 일정: 월간 캘린더로 지난 경기 스코어와 예정 경기를 보고, 경기를 눌러 세트별 결과를 확인한다."""
from datetime import timedelta

import pandas as pd
import streamlit as st

from utils.data_loader import has_data, load_schedule
from utils.teams import lineage_of, season_aliases
from utils.match_view import GOLD, LEAGUE_COLOR, render_match, short

st.title("📅 경기 일정")
st.caption("LCK와 국제 대회 경기를 캘린더로 보여줍니다. 지난 경기는 세트 스코어, 예정 경기는 시작 시간(한국 시간)이 "
           "표시되고, 경기를 누르면 아래에 세트별 결과가 나옵니다.")

if not has_data():
    st.warning("아직 수집된 데이터가 없습니다.")
    st.stop()

sched = load_schedule().dropna(subset=["datetime_kst"]).sort_values("datetime_kst")


# ------------------------------------------------------------------ 필터
with st.container(border=True):
    c1, c2 = st.columns([3, 2])
    leagues = c1.pills("대회", list(LEAGUE_COLOR), selection_mode="multi", default=list(LEAGUE_COLOR))
    played = pd.concat([sched[[c, "datetime_kst"]].rename(columns={c: "team"}) for c in ("team1", "team2")]).dropna()
    all_teams = sorted(set(season_aliases(played).values()))   # 같은 팀의 여러 이름은 최근 이름 하나로
    team_filter = c2.selectbox("팀", all_teams, index=None, placeholder="전체 팀 (선택하면 그 팀 경기만)")

view = sched[sched["league_short"].isin(leagues or [])]
if team_filter:
    names = lineage_of(team_filter)          # 이름이 바뀐 시기의 경기도 함께
    view = view[view["team1"].isin(names) | view["team2"].isin(names)]

now = pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None)
upcoming = view[view["winner"].isna() & (view["datetime_kst"] >= now - timedelta(hours=6))]
if view.empty:
    st.info("조건에 맞는 경기가 없습니다.")
    st.stop()
# 처음 열 달: 예정 경기가 있으면 가장 가까운 예정 경기, 없으면 가장 최근 경기
start_at = upcoming["datetime_kst"].min() if not upcoming.empty else view["datetime_kst"].max()
latest = view.loc[view["winner"].notna(), "datetime_kst"].max()
status = (f"표시 중 <b>{len(view):,}</b>경기 · 예정 <b>{len(upcoming)}</b>경기 · "
          f"가장 최근 경기 <b>{latest:%Y.%m.%d}</b>")
legend = "".join(f"<span style='display:inline-flex;align-items:center;gap:4px;margin-left:12px'>"
                 f"<span style='width:10px;height:10px;border-radius:3px;background:{c}'></span>{n}</span>"
                 for n, c in LEAGUE_COLOR.items() if n in (leagues or []))
st.markdown(f"<div style='display:flex;flex-wrap:wrap;justify-content:space-between;font-size:0.85rem;"
            f"opacity:0.85;margin:4px 0 8px'><span>{status}</span><span>{legend}</span></div>",
            unsafe_allow_html=True)
if upcoming.empty:
    st.caption("현재 등록된 예정 경기가 없습니다 (비시즌). 새 시즌 일정이 발표되면 매일 자동 업데이트로 추가됩니다.")


# ------------------------------------------------------------------ 캘린더
def event_title(r) -> str:
    a, b = short(r.team1), short(r.team2)
    if pd.notna(r.winner):
        return f"{a} {int(r.team1_score)}:{int(r.team2_score)} {b}"
    return f"{r.datetime_kst:%H:%M} {a} vs {b}"


def day_end(t: pd.Timestamp) -> pd.Timestamp:
    """경기 표시 끝 시간: 시작 1시간 뒤, 단 시작한 날을 넘기지 않는다 (밤 경기도 하루에만 표시)."""
    return min(t + timedelta(hours=1), t.normalize() + timedelta(hours=23, minutes=59))


events = [{
    "id": r.match_id,
    "title": event_title(r),
    "start": r.datetime_kst.strftime("%Y-%m-%dT%H:%M:%S"),
    "end": day_end(r.datetime_kst).strftime("%Y-%m-%dT%H:%M:%S"),
    "backgroundColor": LEAGUE_COLOR.get(r.league_short, "#6B7280") + "1F",   # 대회 색을 옅게
    "borderColor": LEAGUE_COLOR.get(r.league_short, "#6B7280"),
    "textColor": "#1F2937",
} for r in view.itertuples()]

# 연도·월을 골라 바로 이동 (< > 버튼으로 몇 년 전까지 넘기지 않아도 되게)
years = list(range(int(view["datetime_kst"].dt.year.max()), int(view["datetime_kst"].dt.year.min()) - 1, -1))
j1, j2, _ = st.columns([1, 1, 4])
jump_year = j1.selectbox("연도", years, index=years.index(start_at.year) if start_at.year in years else 0,
                         format_func=lambda y: f"{y}년", key="cal_year")
jump_month = j2.selectbox("월", list(range(1, 13)), index=start_at.month - 1, format_func=lambda m: f"{m}월",
                          key="cal_month")
initial = pd.Timestamp(year=jump_year, month=jump_month, day=1)

options = {
    "initialView": "dayGridMonth",
    "initialDate": initial.strftime("%Y-%m-%d"),
    "locale": "ko",
    "headerToolbar": {"left": "title", "center": "", "right": "today prev,next dayGridMonth,listMonth"},
    "buttonText": {"today": "오늘", "month": "달력", "list": "목록"},
    "dayMaxEvents": 3,
    "displayEventTime": False,
    "eventDisplay": "block",
    "nextDayThreshold": "23:59:59",   # 자정을 넘기는 경기도 시작한 날에만 표시
    "fixedWeekCount": False,
    "height": 620,
}
custom_css = f"""
    .fc {{ font-family: inherit; }}
    .fc .fc-toolbar-title {{ font-size: 1.15rem; font-weight: 700; color: #111827; }}
    .fc .fc-button {{ background: #fff; border: 1px solid #E5E7EB; color: #374151; font-size: 0.8rem;
                      padding: 4px 10px; box-shadow: none; text-transform: none; }}
    .fc .fc-button:hover {{ background: #F9FAFB; color: #111827; border-color: #D1D5DB; }}
    .fc .fc-button-primary:not(:disabled).fc-button-active,
    .fc .fc-button-primary:not(:disabled):active {{ background: {GOLD}; border-color: {GOLD}; color: #fff; }}
    .fc .fc-button:focus {{ box-shadow: none; }}
    .fc-theme-standard td, .fc-theme-standard th, .fc-theme-standard .fc-scrollgrid {{ border-color: #F1F1F1; }}
    .fc .fc-col-header-cell-cushion {{ font-size: 0.78rem; color: #6B7280; font-weight: 600; padding: 6px 0; }}
    .fc .fc-day-sun .fc-col-header-cell-cushion, .fc .fc-day-sun .fc-daygrid-day-number {{ color: #DC2626; }}
    .fc .fc-day-sat .fc-col-header-cell-cushion, .fc .fc-day-sat .fc-daygrid-day-number {{ color: #2563EB; }}
    .fc .fc-daygrid-day-number {{ font-size: 0.75rem; color: #6B7280; padding: 4px 6px; }}
    .fc .fc-day-today {{ background: rgba(200,155,60,0.08) !important; }}
    .fc .fc-day-other .fc-daygrid-day-number {{ opacity: 0.35; }}
    .fc .fc-daygrid-block-event {{ border-width: 0 0 0 3px; border-radius: 5px; margin: 1px 3px; }}
    .fc .fc-event-main {{ padding: 1px 5px; }}
    .fc .fc-event-title {{ font-size: 0.7rem; font-weight: 600; white-space: nowrap; overflow: hidden;
                           text-overflow: ellipsis; }}
    .fc .fc-daygrid-event {{ cursor: pointer; }}
    .fc .fc-daygrid-event:hover {{ filter: brightness(0.95); }}
    .fc .fc-daygrid-more-link {{ font-size: 0.7rem; color: #6B7280; }}
    .fc .fc-list-event:hover td {{ background: #F9FAFB; cursor: pointer; }}
"""

try:
    from streamlit_calendar import calendar
    state = calendar(events=events, options=options, custom_css=custom_css,
                     callbacks=["eventClick"],
                     key=f"cal_{'-'.join(leagues or [])}_{team_filter}_{jump_year}_{jump_month}")
    if isinstance(state, dict) and state.get("callback") == "eventClick":
        st.session_state["schedule_match"] = state["eventClick"]["event"]["id"]
except Exception as exc:  # 캘린더 컴포넌트를 못 쓰는 환경이면 목록으로 대체
    st.warning(f"캘린더를 표시하지 못해 목록으로 보여줍니다. ({exc})")

with st.expander("📋 목록에서 경기 고르기 · 📥 내 캘린더에 추가"):
    recent = view.sort_values("datetime_kst", ascending=False).head(300)
    labels = {r.match_id: f"{r.datetime_kst:%Y-%m-%d} · {r.league_short} · {event_title(r)}"
              for r in recent.itertuples()}
    pick = st.selectbox("경기", list(labels), index=None, placeholder="경기를 선택하세요 (최근 300경기)",
                        format_func=labels.get)
    if pick:
        st.session_state["schedule_match"] = pick

    def to_ics(df: pd.DataFrame) -> str:
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LCK Insight//KO"]
        for r in df.itertuples():
            start = (r.datetime_kst - timedelta(hours=9)).strftime("%Y%m%dT%H%M%SZ")   # KST → UTC
            end = (r.datetime_kst + timedelta(hours=-9 + 2)).strftime("%Y%m%dT%H%M%SZ")
            lines += ["BEGIN:VEVENT", f"UID:{abs(hash(r.match_id))}@lck-insight",
                      f"DTSTART:{start}", f"DTEND:{end}",
                      f"SUMMARY:[{r.league_short}] {r.team1} vs {r.team2}",
                      f"DESCRIPTION:{r.tournament} {r.tab}", "END:VEVENT"]
        return "\r\n".join(lines + ["END:VCALENDAR"])

    if upcoming.empty:
        st.caption("📥 예정 경기가 등록되면 선택한 대회·팀의 일정을 .ics 파일로 내려받아 "
                   "구글·애플 캘린더에 추가할 수 있습니다.")
    else:
        st.download_button(f"📥 예정 경기 {len(upcoming)}개를 캘린더 파일(.ics)로 받기", to_ics(upcoming),
                           file_name="lck_schedule.ics", mime="text/calendar")

# ------------------------------------------------------------------ 경기 상세
match_id = st.session_state.get("schedule_match")
if match_id is None or match_id not in set(sched["match_id"]):
    st.info("👆 캘린더나 목록에서 경기를 누르면 세트별 결과가 여기에 나타납니다.")
    st.stop()

render_match(match_id)
