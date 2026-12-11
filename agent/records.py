"""연습 기록 저장과 관리자 리포트용 집계."""
import json
import time
from pathlib import Path

from agent.grader import SCORE_KEYS

DATA = Path(__file__).resolve().parent.parent / "data" / "records.jsonl"


def save(record):
    DATA.parent.mkdir(exist_ok=True)
    record = dict(record, time=time.strftime("%Y-%m-%d %H:%M"))
    with DATA.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def load():
    if not DATA.exists():
        return []
    out = []
    for line in DATA.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def summarize(records):
    """연습자별 요약: 시도 수, 단계별 통과, 항목별 평균 점수, 가장 약한 항목."""
    people = {}
    for r in records:
        p = people.setdefault(r["trainee"], {"attempts": 0, "passed": {1: 0, 2: 0, 3: 0}, "tried": {1: 0, 2: 0, 3: 0},
                                             "scores": {k: [] for k in SCORE_KEYS}, "levels": []})
        p["attempts"] += 1
        p["tried"][r["stage"]] += 1
        if r["outcome"] == "pass":
            p["passed"][r["stage"]] += 1
        for k in SCORE_KEYS:
            v = r.get("scores", {}).get(k)
            if isinstance(v, int):
                p["scores"][k].append(v)
        if r.get("level"):
            p["levels"].append(r["level"])
    rows = []
    for name, p in people.items():
        avg = {k: round(sum(v) / len(v), 1) if v else None for k, v in p["scores"].items()}
        scored = {k: v for k, v in avg.items() if v is not None}
        weakest = min(scored, key=scored.get) if scored else "-"
        rows.append({"name": name, "attempts": p["attempts"], "passed": p["passed"], "tried": p["tried"],
                     "avg": avg, "weakest": weakest, "levels": p["levels"]})
    return sorted(rows, key=lambda r: r["name"])


TIPS = {
    "공감·사과": "응대 첫 문장을 \"불편 드려 죄송합니다\" 또는 \"그러셨군요\"로 시작하는 연습을 해보세요.",
    "해결책": "사과 뒤에 '무엇을, 언제까지' 해줄지 구체적으로 말하는 연습이 필요해요. 예: \"3분 안에 다시 만들어드릴게요.\"",
    "말투": "'~요/~습니다'로 끝내고, 손님 탓으로 들리는 말(\"아까 그렇게 말씀하셔서\")을 피하세요.",
    "규정 준수": "환불·재제조 규정을 먼저 확인하세요. 안 되는 건 이유와 함께 규정 안의 대안을 제시해야 해요.",
}
