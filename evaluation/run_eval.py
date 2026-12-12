"""합격 기준 5개를 자동으로 확인한다.

실행: python -m evaluation.run_eval
결과: evaluation/results.json, evaluation/results.md
AI 반응이 매번 달라질 수 있어서 기준 1, 2, 5는 같은 입력을 세 번 돌려 더 많이 나온 결과로 판정한다.
기준 3은 기준 1·2·4에서 나온 손님 응답 90개에 추가 10개를 더한 100개로 확인한다 (무료 등급 호출 수 절약).
"""
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent import customer, grader
from agent.llm import is_mock, provider, model_for, ToolCallError
from evaluation.cases import GOOD, BAD, GENERIC, GRADED

OUT = Path(__file__).resolve().parent
RUNS = 3
WORKERS = 6


def _turn(stage, reply):
    history = [{"role": "customer", "text": customer.opening_line(stage)}, {"role": "staff", "text": reply}]
    try:
        return customer.respond(stage, customer.START_SATISFACTION, history)
    except ToolCallError as e:
        return {"error": str(e), "action": None, "delta": 0, "retries": 3}


def _grade(stage, reply):
    history = [{"role": "customer", "text": customer.opening_line(stage)}, {"role": "staff", "text": reply}]
    try:
        return grader.grade(stage, history)["level"]
    except ToolCallError:
        return None


def _pool(fn, jobs, progress, label):
    out = [None] * len(jobs)
    done = 0
    workers = 2 if provider() == "gemini" else WORKERS
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(fn, *j): i for i, j in enumerate(jobs)}
        for f in futs:
            out[futs[f]] = f.result()
            done += 1
            if progress:
                progress(label, done, len(jobs))
    return out


def majority(values):
    return Counter(values).most_common(1)[0][0]


def run(progress=None):
    started = time.time()
    res = {"mode": "테스트 모드(가짜 응답)" if is_mock() else "실제 AI",
           "customer_model": model_for("customer"), "grader_model": model_for("grader"), "criteria": []}
    all_turns = []

    # 기준 1
    jobs = [(s, r) for s, r in GOOD for _ in range(RUNS)]
    outs = _pool(_turn, jobs, progress, "기준 1: 잘한 응대")
    all_turns += outs
    rows = []
    for i, (s, r) in enumerate(GOOD):
        runs = outs[i * RUNS:(i + 1) * RUNS]
        acts = [o["action"] for o in runs]
        rows.append({"stage": s, "reply": r, "actions": acts, "deltas": [o["delta"] for o in runs], "final": majority(acts)})
    n = sum(r["final"] == "결제하고 나가기" for r in rows)
    res["criteria"].append({"id": 1, "name": "잘한 응대 10개 중 8개 이상에서 손님이 결제하고 나간다",
                            "result": f"{n}/10", "passed": n >= 8, "rows": rows})

    # 기준 2
    jobs = [(s, r) for s, r in BAD for _ in range(RUNS)]
    outs = _pool(_turn, jobs, progress, "기준 2: 못한 응대")
    all_turns += outs
    rows = []
    for i, (s, r) in enumerate(BAD):
        runs = outs[i * RUNS:(i + 1) * RUNS]
        hits = [(o["delta"] < 0 or o["action"] == "매니저 찾기") for o in runs]
        rows.append({"stage": s, "reply": r, "actions": [o["action"] for o in runs],
                     "deltas": [o["delta"] for o in runs], "final": majority(hits)})
    n = sum(r["final"] for r in rows)
    res["criteria"].append({"id": 2, "name": "못한 응대 10개 중 8개 이상에서 만족도가 떨어지거나 손님이 매니저를 찾는다",
                            "result": f"{n}/10", "passed": n >= 8, "rows": rows})

    # 기준 4
    jobs = [(s, g) for g in GENERIC for s in (1, 2, 3)]
    outs = _pool(_turn, jobs, progress, "기준 4: 단계별 난이도")
    all_turns += outs
    avg = {}
    for s in (1, 2, 3):
        ds = [o["delta"] for (st, _), o in zip(jobs, outs) if st == s]
        avg[s] = round(sum(ds) / len(ds), 1)
    ok = avg[1] > avg[2] > avg[3]
    # 보완 측정: 각 단계의 모범 응대(기준 1에서 쓴 잘한 응대)를 넣었을 때 평균 상승폭
    c1 = next(c for c in res["criteria"] if c["id"] == 1)
    good_avg = {}
    for st_ in (1, 2, 3):
        ds = [d for r in c1["rows"] if r["stage"] == st_ for d in r["deltas"]]
        good_avg[st_] = round(sum(ds) / len(ds), 1) if ds else 0.0
    res["criteria"].append({"id": 4, "name": "같은 대답 10개를 넣으면 평균 만족도 상승폭이 1단계 > 2단계 > 3단계",
                            "result": f"1단계 {avg[1]:+} / 2단계 {avg[2]:+} / 3단계 {avg[3]:+}", "passed": ok, "avg": avg,
                            "note": (f"보완 측정(각 단계 모범 응대의 평균 상승폭): 1단계 {good_avg[1]:+} / 2단계 {good_avg[2]:+} / 3단계 {good_avg[3]:+}"
                                     f" → {'1>2>3 성립' if good_avg[1] > good_avg[2] > good_avg[3] else '1>2>3 불성립'}"),
                            "good_avg": good_avg})

    # 기준 3: 기준 1·2·4의 손님 응답 90개 + 추가 10개
    extra = [(s, r) for s, r, _ in GRADED[:10]]
    all_turns += _pool(_turn, extra, progress, "기준 3: 추가 응답")
    outs = all_turns[:100]
    valid = sum(o["action"] in customer.ACTIONS for o in outs)
    retried = sum(1 for o in outs if o.get("retries", 0) > 0)
    res["criteria"].append({"id": 3, "name": "대화 100번 동안 손님은 항상 다섯 가지 행동 중 하나만 고른다",
                            "result": f"{valid}/{len(outs)}", "passed": valid == len(outs) == 100,
                            "note": f"형식이 어긋나 다시 요청한 경우 {retried}번 (재요청 후 최종 결과 기준)",
                            "action_counts": dict(Counter(o["action"] for o in outs))})

    # 기준 5
    jobs = [(s, r) for s, r, _ in GRADED for _ in range(RUNS)]
    outs = _pool(_grade, jobs, progress, "기준 5: 채점 AI 일치")
    rows = []
    for i, (s, r, label) in enumerate(GRADED):
        levels = outs[i * RUNS:(i + 1) * RUNS]
        final = majority(levels)
        rows.append({"stage": s, "reply": r, "mine": label, "ai": final, "runs": levels, "match": final == label})
    n = sum(r["match"] for r in rows)
    res["criteria"].append({"id": 5, "name": "내가 등급을 매긴 응대 20개 중 15개 이상에서 채점 AI의 평가가 같다",
                            "result": f"{n}/20", "passed": n >= 15, "rows": rows})

    res["criteria"].sort(key=lambda c: c["id"])
    res["seconds"] = round(time.time() - started)
    res["time"] = time.strftime("%Y-%m-%d %H:%M")
    return res


def to_markdown(res):
    lines = [f"# 합격 기준 테스트 결과", "",
             f"- 실행: {res['time']} / 모드: {res['mode']} / 손님 모델: {res['customer_model']} / 채점 모델: {res['grader_model']} / {res['seconds']}초", "",
             "| # | 기준 | 결과 | 판정 |", "|---|---|---|---|"]
    for c in res["criteria"]:
        lines.append(f"| {c['id']} | {c['name']} | {c['result']} | {'통과' if c['passed'] else '실패'} |")
    for c in res["criteria"]:
        lines += ["", f"## 기준 {c['id']}", c["name"], "", f"결과: {c['result']} ({'통과' if c['passed'] else '실패'})"]
        if c.get("note"):
            lines.append(f"- {c['note']}")
        if c.get("action_counts"):
            lines.append("- 행동 분포: " + ", ".join(f"{k} {v}" for k, v in c["action_counts"].items()))
        if c["id"] in (1, 2):
            lines += ["", "| 단계 | 직원 응대 | 손님 행동 (3회) | 판정 |", "|---|---|---|---|"]
            for r in c["rows"]:
                mark = r["final"] if c["id"] == 1 else ("O" if r["final"] else "X")
                lines.append(f"| {r['stage']} | {r['reply']} | {', '.join(map(str, r['actions']))} | {mark} |")
        if c["id"] == 5:
            lines += ["", "| 단계 | 직원 응대 | 내 등급 | AI 등급 (3회 다수결) | 일치 |", "|---|---|---|---|---|"]
            for r in c["rows"]:
                lines.append(f"| {r['stage']} | {r['reply']} | {r['mine']} | {r['ai']} ({', '.join(map(str, r['runs']))}) | {'O' if r['match'] else 'X'} |")
    return "\n".join(lines) + "\n"


def save(res):
    (OUT / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "results.md").write_text(to_markdown(res), encoding="utf-8")


if __name__ == "__main__":
    def pr(label, d, t):
        if d == t or d % 10 == 0:
            print(f"{label}: {d}/{t}", flush=True)
    r = run(pr)
    save(r)
    for c in r["criteria"]:
        print(f"기준 {c['id']}: {c['result']} {'통과' if c['passed'] else '실패'}")
    print(f"모드: {r['mode']}, {r['seconds']}초. 결과는 evaluation/results.md")
