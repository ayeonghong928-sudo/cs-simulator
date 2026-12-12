"""Customer Service Simulator — 카페 신입을 위한 AI 손님 응대 연습."""
import json
from pathlib import Path

import streamlit as st

from agent import customer, grader, records
from agent.llm import is_mock, _secret, ToolCallError, provider, model_for

st.set_page_config(page_title="Customer Service Simulator", page_icon="☕", layout="wide")

MAX_SESSION_TURNS = 20
ACTION_STYLE = {
    "결제하고 나가기": ("#2A9D8F", "💳"),
    "더 묻기": ("#5B7DB1", "❓"),
    "불만 말하기": ("#E2704A", "😤"),
    "다른 요청하기": ("#B07CC6", "🔁"),
    "매니저 찾기": ("#C0392B", "🚨"),
}
CHECK_LABELS = {"apologized": "공감·사과", "offered_solution": "해결책", "polite": "친절한 말투", "follows_policy": "규정 준수"}
OUTCOME_STYLE = {"pass": ("#2A9D8F", "🎉"), "left": ("#C0392B", "🚪"), "manager": ("#C0392B", "🚨"),
                 "paid_low": ("#D9A441", "😐"), "timeout": ("#8A7A6A", "⌛")}

st.markdown("""
<style>
:root { --ink:#3B2618; --sub:#8A6A52; --card:#FFFDF9; --line:#EEDFCC; --accent:#E2704A; }
.stApp { background: #F8F1E7; }
section[data-testid="stSidebar"] { background: #F1E4D3; }
h1, h2, h3, p, li, label, .stMarkdown { color: var(--ink); }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 16px 18px; margin-bottom: 12px; }
.kicker { font-size: 12px; font-weight: 700; color: var(--sub); letter-spacing: .5px; }
.big { font-size: 40px; font-weight: 800; line-height: 1.1; }
.bar { height: 14px; border-radius: 8px; background: #EFE3D3; position: relative; overflow: hidden; margin: 8px 0 4px; }
.bar > div { height: 100%; border-radius: 8px; }
.bar .line { position: absolute; left: 70%; top: 0; bottom: 0; width: 2px; background: #3B2618; opacity: .5; }
.chip { display:inline-block; padding: 3px 10px; border-radius: 999px; font-size: 13px; font-weight: 700; margin: 2px 4px 2px 0; }
.badge { display:inline-block; padding: 6px 12px; border-radius: 10px; color: #fff; font-weight: 800; font-size: 16px; }
.small { font-size: 13px; color: var(--sub); }
.banner { border-radius: 14px; padding: 14px 18px; color: #fff; font-weight: 800; font-size: 18px; margin: 6px 0 12px; }
</style>
""", unsafe_allow_html=True)


def skill_section(stage, title):
    text = customer.load_skill(stage)
    if f"## {title}" not in text:
        return ""
    part = text.split(f"## {title}", 1)[1].split("##", 1)[0]
    return " ".join(l.strip("- ").strip() for l in part.strip().splitlines() if l.strip())


AVATAR = {1: "🧑‍💼", 2: "🙎", 3: "🧔"}
WHO = {1: "출근길 20대 직장인", 2: "점심시간 30대 손님", 3: "단호한 40대 손님"}


def mood(v):
    return ("😊", "만족") if v >= 70 else (("🙂", "괜찮음") if v >= 50 else (("😐", "애매함") if v >= 35 else ("😠", "불만")))


st.markdown("""
<style>
.hero { background: linear-gradient(120deg,#6B3E26 0%,#A0552F 55%,#E2704A 100%); border-radius: 20px; padding: 22px 26px; color:#FFF6EC; margin-bottom: 14px; }
.hero h1 { color:#FFF6EC !important; font-size: 28px; margin: 0 0 4px; }
.hero p { color:#FBE3CF !important; margin: 0; font-size: 15px; }
.hero .stats { display:flex; gap:10px; margin-top:14px; flex-wrap:wrap; }
.hero .stat { background: rgba(255,255,255,.14); border:1px solid rgba(255,255,255,.25); border-radius: 12px; padding: 8px 14px; font-size: 13px; color:#FFF6EC; }
.hero .stat b { font-size: 18px; display:block; }
.steps { display:flex; gap:10px; margin-bottom: 14px; }
.step { flex:1; background: var(--card); border:1px solid var(--line); border-radius: 14px; padding: 12px 14px; }
.step.now { border:2px solid var(--accent); box-shadow: 0 6px 18px rgba(226,112,74,.15); }
.step.done { background:#EAF6F3; border-color:#BFE3DC; }
.step .n { font-size:12px; font-weight:800; color: var(--sub); }
.step .t { font-size:16px; font-weight:800; margin-top:2px; }
.step .s { font-size:12px; color: var(--sub); margin-top:2px; }
.persona { display:flex; gap:14px; align-items:center; background: var(--card); border:1px solid var(--line); border-radius:16px; padding: 14px 16px; margin-bottom: 10px; }
.persona .av { font-size: 40px; width:60px; height:60px; border-radius: 16px; background:#F6E6D5; display:flex; align-items:center; justify-content:center; }
.persona .nm { font-weight:800; font-size:16px; }
.persona .ds { font-size:13px; color: var(--sub); margin-top:2px; }
.persona .md { margin-left:auto; text-align:center; font-size:12px; color: var(--sub); }
.persona .md span { font-size: 30px; display:block; }
.tips { display:flex; gap:8px; margin-top:10px; }
.tip { flex:1; background:#FFF7EE; border:1px dashed #E8C9AA; border-radius:12px; padding:10px 12px; font-size:13px; }
.tip b { display:block; color:#A0552F; font-size:12px; margin-bottom:2px; }
</style>
""", unsafe_allow_html=True)


# ---------- 상태 ----------
def new_stage(stage):
    ss = st.session_state
    ss.stage = stage
    ss.sat = customer.START_SATISFACTION
    ss.history = [{"role": "customer", "text": customer.opening_line(stage)}]
    ss.events = []
    ss.status = None
    ss.status_msg = None
    ss.feedback = None


ss = st.session_state
if "stage" not in ss:
    ss.turns_used = 0
    ss.cleared = set()
    new_stage(1)

access_code = _secret("ACCESS_CODE")

# ---------- 사이드바 ----------
with st.sidebar:
    st.markdown("## ☕ Customer Service Simulator")
    st.caption("카페 신입을 위한 AI 손님 응대 연습")
    if is_mock():
        st.warning("테스트 모드: API 키가 없어 규칙 기반 가짜 손님이 응답해요.")
    else:
        st.caption(f"손님 AI: {model_for('customer')} · 채점 AI: {model_for('grader')}")
    trainee = st.text_input("연습자 이름", value=ss.get("trainee", ""), placeholder="예: 홍아영")
    ss.trainee = trainee.strip()
    unlocked = True
    if access_code:
        code = st.text_input("입장 코드", type="password")
        unlocked = code == access_code
        if not unlocked:
            st.info("입장 코드를 넣어야 대화할 수 있어요. (API 비용 보호)")
    st.divider()
    choice = st.radio("연습 단계", [1, 2, 3], index=ss.stage - 1,
                      format_func=lambda s: f"{s}단계 · {customer.STAGE_TITLES[s]}{' ✅' if s in ss.cleared else ''}")
    if choice != ss.stage:
        new_stage(choice)
        st.rerun()
    if st.button("이 단계 처음부터", use_container_width=True):
        new_stage(ss.stage)
        st.rerun()
    left = MAX_SESSION_TURNS - ss.turns_used
    st.caption(f"이번 접속에서 남은 대화: {left}/{MAX_SESSION_TURNS}턴")

_recs = records.load()
st.markdown(f"""<div class="hero"><h1>☕ Customer Service Simulator</h1>
<p>첫 근무 전에, 실수해도 괜찮은 손님과 먼저 연습해요. AI 손님이 내 말을 보고 스스로 판단해 반응하고, 끝나면 매니저 AI가 피드백을 줘요.</p>
<div class="stats"><div class="stat"><b>{len(ss.cleared)} / 3</b>통과한 단계</div>
<div class="stat"><b>{MAX_SESSION_TURNS - ss.turns_used}</b>남은 대화 턴</div>
<div class="stat"><b>{len(_recs)}</b>누적 연습 기록</div>
<div class="stat"><b>5가지</b>손님이 고르는 행동</div></div></div>""", unsafe_allow_html=True)

tab_practice, tab_report, tab_eval = st.tabs(["🎧 응대 연습", "📋 관리자 리포트", "✅ 합격 기준 테스트"])


# ---------- 합격 기준 테스트: 서버 백그라운드 실행 ----------
import threading


@st.cache_resource
def eval_job():
    return {"running": False, "label": "", "done": 0, "total": 0, "error": None}


def start_eval_job():
    job = eval_job()
    if job["running"]:
        return
    job.update(running=True, label="준비 중", done=0, total=0, error=None)

    def work():
        from evaluation import run_eval
        try:
            def prog(label, d, t):
                job.update(label=label, done=d, total=t)
            run_eval.save(run_eval.run(prog))
        except Exception as e:
            job["error"] = str(e)
        finally:
            job["running"] = False

    threading.Thread(target=work, daemon=True).start()


# ---------- 연습 ----------
def sat_color(v):
    return "#2A9D8F" if v >= 70 else ("#D9A441" if v >= 35 else "#E2704A")


def handle_reply(text):
    ss.history.append({"role": "staff", "text": text})
    ss.turns_used += 1
    with st.spinner("손님이 생각하는 중..."):
        try:
            r = customer.respond(ss.stage, ss.sat, ss.history)
        except ToolCallError as e:
            ss.history.pop()
            st.error(f"손님 AI가 정해진 행동을 고르지 못했어요. 다시 말해주세요. ({e})")
            return
        except Exception as e:
            ss.history.pop()
            st.error(f"AI 호출 중 오류가 났어요: {e}")
            return
    before = ss.sat
    ss.sat = r["satisfaction"]
    ss.history.append({"role": "customer", "text": r["utterance"]})
    ss.events.append(dict(r, before=before))
    staff_turns = sum(h["role"] == "staff" for h in ss.history)
    status, msg = customer.outcome(r, staff_turns)
    if status:
        ss.status, ss.status_msg = status, msg
        if status == "pass":
            ss.cleared.add(ss.stage)
        with st.spinner("매니저가 피드백을 쓰는 중..."):
            try:
                ss.feedback = grader.grade(ss.stage, ss.history)
            except Exception as e:
                ss.feedback = {"error": str(e)}
        fb = ss.feedback or {}
        records.save({"trainee": ss.trainee or "이름 없음", "stage": ss.stage, "outcome": status,
                      "satisfaction": ss.sat, "turns": staff_turns, "level": fb.get("level"),
                      "scores": fb.get("scores", {}), "history": ss.history})


with tab_practice:
    steps_html = ""
    for _s in (1, 2, 3):
        cls = "now" if _s == ss.stage else ("done" if _s in ss.cleared else "")
        badge = "진행 중" if _s == ss.stage else ("통과 ✅" if _s in ss.cleared else "대기")
        steps_html += (f'<div class="step {cls}"><div class="n">{_s}단계 · {badge}</div>'
                       f'<div class="t">{customer.STAGE_TITLES[_s]}</div><div class="s">{WHO[_s]}</div></div>')
    st.markdown(f'<div class="steps">{steps_html}</div>', unsafe_allow_html=True)
    col_chat, col_side = st.columns([3, 2], gap="large")
    with col_side:
        c = sat_color(ss.sat)
        st.markdown(f"""<div class="card"><div class="kicker">손님 만족도</div>
<div class="big" style="color:{c}">{ss.sat}<span style="font-size:18px;color:#8A6A52"> / 100</span></div>
<div class="bar"><div style="width:{ss.sat}%;background:{c}"></div><div class="line"></div></div>
<div class="small">세로선 = 통과선 70</div></div>""", unsafe_allow_html=True)
        if ss.events:
            e = ss.events[-1]
            color, icon = ACTION_STYLE[e["action"]]
            chips = "".join(
                f'<span class="chip" style="background:{"#E3F4F1" if v else "#FBE7E0"};color:{"#1E7A6E" if v else "#B34A2A"}">'
                f'{"✓" if v else "✗"} {CHECK_LABELS[k]}</span>' for k, v in e["checks"].items())
            st.markdown(f"""<div class="card"><div class="kicker">손님의 판단 (에이전트)</div>
<div style="margin:6px 0"><span class="badge" style="background:{color}">{icon} {e['action']}</span>
<span style="font-weight:800;margin-left:8px;color:{'#2A9D8F' if e['delta'] >= 0 else '#E2704A'}">{e['delta']:+d}</span></div>
<div style="margin:6px 0">{chips}</div>
<div class="small">이유: {e['reason']}</div></div>""", unsafe_allow_html=True)
            with st.expander(f"턴별 판단 기록 ({len(ss.events)})"):
                for i, ev in enumerate(ss.events, 1):
                    st.markdown(f"**{i}턴** · {ev['action']} · 만족도 {ev['before']} → {ev['satisfaction']} ({ev['delta']:+d})"
                                + (f" · 형식 오류로 {ev['retries']}번 재요청" if ev.get("retries") else ""))
                    st.caption(ev["reason"])
        else:
            st.markdown('<div class="card"><div class="kicker">손님의 판단 (에이전트)</div>'
                        '<div class="small">직원이 대답하면 손님이 사과·해결책·말투·규정을 보고 다섯 가지 행동 중 하나를 골라요.<br>'
                        '💳 결제하고 나가기 · ❓ 더 묻기 · 😤 불만 말하기 · 🔁 다른 요청하기 · 🚨 매니저 찾기</div></div>',
                        unsafe_allow_html=True)
        with st.expander("📄 매장 규정 보기"):
            st.markdown(customer.load_policy())

    with col_chat:
        em, ml = mood(ss.sat)
        want = skill_section(ss.stage, "원하는 것")
        st.markdown(f"""<div class="persona"><div class="av">{AVATAR[ss.stage]}</div>
<div><div class="nm">오늘의 손님 · {WHO[ss.stage]}</div><div class="ds">원하는 것: {want}</div></div>
<div class="md"><span>{em}</span>{ml}</div></div>""", unsafe_allow_html=True)
        chat = st.container(height=380)
        with chat:
            for h in ss.history:
                if h["role"] == "customer":
                    with st.chat_message("손님", avatar="🙋"):
                        st.write(h["text"])
                else:
                    with st.chat_message("직원", avatar="🧑‍🍳"):
                        st.write(h["text"])
        if ss.status:
            color, icon = OUTCOME_STYLE[ss.status]
            st.markdown(f'<div class="banner" style="background:{color}">{icon} {ss.status_msg}</div>', unsafe_allow_html=True)
        disabled = (not unlocked) or ss.status is not None or ss.turns_used >= MAX_SESSION_TURNS
        placeholder = "직원으로서 손님에게 답해보세요" if not disabled else (
            "대화가 끝났어요. 아래에서 다음으로 넘어가세요" if ss.status else
            ("입장 코드를 넣어주세요" if not unlocked else "이번 접속의 대화 횟수를 다 썼어요"))
        reply = st.chat_input(placeholder, disabled=disabled)
        if reply:
            handle_reply(reply.strip())
            st.rerun()
        st.markdown('<div class="tips"><div class="tip"><b>① 공감·사과</b>"불편 드려 죄송합니다"</div>'
                    '<div class="tip"><b>② 이유 설명</b>"규정상 ~라서요"</div>'
                    '<div class="tip"><b>③ 해결책</b>"대신 ~해드릴게요"</div></div>', unsafe_allow_html=True)

    if ss.status:
        fb = ss.feedback or {}
        st.markdown("### 📝 매니저 피드백 (채점 AI)")
        if fb.get("error"):
            st.error(f"피드백을 만들지 못했어요: {fb['error']}")
        elif fb:
            cols = st.columns(5)
            cols[0].metric("종합 등급", fb["level"])
            for col, k in zip(cols[1:], grader.SCORE_KEYS):
                col.metric(k, f"{fb['scores'][k]} / 5")
            a, b = st.columns(2)
            with a:
                st.markdown("**잘한 점**")
                for s in fb["strengths"]:
                    st.markdown(f"- {s}")
            with b:
                st.markdown("**아쉬운 점**")
                for s in fb["improvements"]:
                    st.markdown(f"- {s}")
        b1, b2 = st.columns(2)
        if b1.button("같은 단계 다시 하기", use_container_width=True):
            new_stage(ss.stage)
            st.rerun()
        if ss.status == "pass" and ss.stage < 3 and b2.button(f"{ss.stage + 1}단계로 →", type="primary", use_container_width=True):
            new_stage(ss.stage + 1)
            st.rerun()


# ---------- 관리자 리포트 ----------
with tab_report:
    st.markdown("### 📋 신입별 연습 리포트")
    st.caption("매장 관리자가 신입들의 연습 기록을 모아 보고, 어떤 응대를 더 연습시켜야 할지 정하는 화면이에요.")
    recs = records.load()
    if not recs:
        st.info("아직 연습 기록이 없어요. 응대 연습을 한 번 끝내면 여기에 쌓여요.")
    else:
        rows = records.summarize(recs)
        for r in rows:
            with st.container(border=True):
                top = st.columns([2, 1, 1, 1, 1])
                top[0].markdown(f"#### {r['name']}")
                top[0].caption(f"연습 {r['attempts']}번 · 등급: " + (", ".join(r["levels"][-5:]) or "-"))
                for i, s in enumerate((1, 2, 3), 1):
                    top[i].metric(f"{s}단계 통과", f"{r['passed'][s]}/{r['tried'][s]}")
                top[4].metric("가장 약한 항목", r["weakest"])
                st.markdown(" · ".join(f"{k} **{v if v is not None else '-'}**" for k, v in r["avg"].items()) + " (5점 만점 평균)")
                if r["weakest"] in records.TIPS:
                    st.markdown(f"💡 추천 연습: {records.TIPS[r['weakest']]}")
        with st.expander(f"최근 기록 ({len(recs)})"):
            for rec in reversed(recs[-15:]):
                st.markdown(f"**{rec['time']}** · {rec['trainee']} · {rec['stage']}단계 · {rec['outcome']} · 만족도 {rec['satisfaction']} · {rec.get('level') or '-'}")
    st.caption("※ 배포 서버가 다시 시작되면 기록이 초기화돼요 (알려진 한계).")


# ---------- 합격 기준 테스트 ----------
with tab_eval:
    st.markdown("### ✅ 합격 기준 자동 테스트")
    st.caption("프로포절의 합격 기준 5개를 미리 써둔 응대로 자동 확인해요. 기준 1·2·5는 세 번씩 돌려 다수결로 판정합니다.")
    path = Path(__file__).parent / "evaluation" / "results.json"
    job = eval_job()
    result = None
    if path.exists():
        result = json.loads(path.read_text(encoding="utf-8"))
    if job["running"]:
        frac = job["done"] / job["total"] if job["total"] else 0.0
        st.progress(frac, text=f"서버에서 실행 중 · {job['label']} {job['done']}/{job['total']}")
        st.caption("창을 닫거나 연결이 끊겨도 서버에서 계속 돌아가요. 잠시 뒤 새로고침 버튼을 눌러 확인하세요.")
        st.button("🔄 진행 상황 새로고침")
    else:
        if job.get("error"):
            st.error(f"지난 실행이 오류로 멈췄어요: {job['error']}")
        if st.button("지금 테스트 실행 (API 호출 약 190번 · 무료 등급은 15~25분)", disabled=not unlocked):
            start_eval_job()
            st.rerun()
    if result:
        st.caption(f"마지막 실행: {result['time']} · {result['mode']} · {result['seconds']}초")
        from evaluation import run_eval as _re
        d1, d2 = st.columns(2)
        d1.download_button("결과 내려받기 (results.md)", _re.to_markdown(result), file_name="results.md", use_container_width=True)
        with st.expander("결과 원문 보기 (README에 붙일 표)"):
            st.code(_re.to_markdown(result), language="markdown")
        d2.download_button("결과 내려받기 (results.json)", json.dumps(result, ensure_ascii=False, indent=1),
                           file_name="results.json", use_container_width=True)
        for c in result["criteria"]:
            with st.container(border=True):
                a, b = st.columns([5, 1])
                a.markdown(f"**기준 {c['id']}.** {c['name']}")
                a.markdown(f"결과: **{c['result']}**" + (f" · {c['note']}" if c.get("note") else ""))
                b.markdown(f"<div class='badge' style='background:{'#2A9D8F' if c['passed'] else '#E2704A'}'>{'통과' if c['passed'] else '실패'}</div>",
                           unsafe_allow_html=True)
                if c.get("rows"):
                    with st.expander("세부 결과"):
                        if c["id"] == 5:
                            st.table([{"단계": r["stage"], "응대": r["reply"], "내 등급": r["mine"], "AI 등급": r["ai"],
                                       "일치": "O" if r["match"] else "X"} for r in c["rows"]])
                        else:
                            st.table([{"단계": r["stage"], "응대": r["reply"], "손님 행동 (3회)": ", ".join(map(str, r["actions"]))}
                                      for r in c["rows"]])
    else:
        st.info("아직 실행 결과가 없어요.")
