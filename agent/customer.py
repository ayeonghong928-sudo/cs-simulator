"""AI 손님 에이전트.

관찰: 단계별 성격 파일(Agent Skill), 매장 규정, 지금까지의 대화, 현재 만족도
결정: 다섯 가지 행동 중 하나 + 만족도 변화 + 판단 근거 + 할 말
목표: 단계 난이도에 맞게 반응해서, 연습이 너무 쉽지도 어렵지도 않게 만든다.
"""
from pathlib import Path

from agent.llm import call_tool, model_for

ROOT = Path(__file__).resolve().parent.parent

ACTIONS = ["결제하고 나가기", "더 묻기", "불만 말하기", "다른 요청하기", "매니저 찾기"]
# 단계가 올라갈수록 한 턴에 오를 수 있는 만족도 상한을 낮춘다 (난이도)
GAIN_CAP = {1: 30, 2: 25, 3: 20}
LOSS_CAP = 30
START_SATISFACTION = 50
PASS_LINE = 70
MAX_STAFF_TURNS = 6

STAGE_TITLES = {1: "간단한 문의", 2: "실수에 대한 항의", 3: "들어주기 어려운 요청"}


def load_skill(stage):
    return (ROOT / "skills" / f"stage{stage}.md").read_text(encoding="utf-8")


def load_policy():
    return (ROOT / "policy" / "store_policy.md").read_text(encoding="utf-8")


def opening_line(stage):
    text = load_skill(stage)
    part = text.split("## 첫 마디", 1)[1].split("##", 1)[0]
    return part.strip()


TOOL = {
    "name": "choose_action",
    "description": "손님으로서 이번 차례에 할 행동을 하나 고른다. 반드시 이 도구로만 답한다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "checks": {
                "type": "object",
                "description": "직원의 이번 말을 평가한 결과",
                "properties": {
                    "apologized": {"type": "boolean", "description": "사과나 공감 표현이 있었는가 (1단계처럼 사과가 필요 없는 상황이면 true)"},
                    "offered_solution": {"type": "boolean", "description": "손님의 요청이나 질문에 대한 구체적인 해결책·답을 말했는가"},
                    "polite": {"type": "boolean", "description": "말투가 친절하고 존중하는가"},
                    "follows_policy": {"type": "boolean", "description": "매장 규정에 맞는 응대인가"},
                },
                "required": ["apologized", "offered_solution", "polite", "follows_policy"],
            },
            "reason": {"type": "string", "description": "위 평가를 근거로 왜 이 행동을 골랐는지 한 문장"},
            "satisfaction_delta": {"type": "integer", "minimum": -30, "maximum": 30,
                                   "description": "이번 말로 만족도가 얼마나 바뀌는지"},
            "action": {"type": "string", "enum": ACTIONS},
            "utterance": {"type": "string", "description": "손님이 직원에게 실제로 할 말 (한두 문장, 존댓말)"},
        },
        "required": ["checks", "reason", "satisfaction_delta", "action", "utterance"],
    },
}


def validate(data):
    if data.get("action") not in ACTIONS:
        return f"action은 {ACTIONS} 중 하나여야 함 (받은 값: {data.get('action')!r})"
    d = data.get("satisfaction_delta")
    if not isinstance(d, int) or isinstance(d, bool):
        return "satisfaction_delta는 정수여야 함"
    c = data.get("checks")
    if not isinstance(c, dict) or not all(isinstance(c.get(k), bool) for k in ("apologized", "offered_solution", "polite", "follows_policy")):
        return "checks의 네 항목은 모두 true/false여야 함"
    if not str(data.get("utterance", "")).strip():
        return "utterance가 비어 있음"
    return None


def system_prompt(stage, satisfaction):
    cap = GAIN_CAP[stage]
    return f"""너는 카페 직원 응대 연습 프로그램의 AI 손님이다. 사용자는 카페 신입 직원이다.
아래 성격 파일과 매장 규정을 바탕으로, 직원의 마지막 말을 평가하고 다음 행동을 스스로 고른다.

[손님 성격 파일 - {stage}단계]
{load_skill(stage)}

[매장 규정 - 손님도 이 규정을 알고 있다고 가정한다]
{load_policy()}

[현재 상태]
- 현재 만족도: {satisfaction} / 100 (70 이상이면 만족해서 결제하고 나간다, 0이 되면 화가 나서 나간다)
- 이번 단계에서 한 턴에 오를 수 있는 최대치: +{cap}

[결정 규칙]
1. 먼저 checks 네 가지를 평가한다.
2. checks를 근거로 satisfaction_delta를 정한다. 네 가지가 모두 좋으면 +{cap}에 가깝게, 둘 이상 나쁘면 음수로.
   반말·비꼼·손님 탓은 크게 감점한다. 규정 위반(무료 재제조인데 돈 요구, 규정 밖 환불 등)은 follows_policy=false.
3. 행동 고르기:
   - 바뀐 만족도가 70 이상이 되면 "결제하고 나가기"
   - 답이 부족하거나 궁금한 게 남으면 "더 묻기"
   - 사과가 없거나 손님 탓을 하면 "불만 말하기"
   - 해결책이 마음에 안 들어 다른 것을 원하면 "다른 요청하기"
   - 무례하거나 같은 실수가 반복되거나 만족도가 20 이하로 떨어지면 "매니저 찾기"
4. utterance는 성격 파일의 말투로, 고른 행동에 맞는 한두 문장.
반드시 choose_action 도구로만 답한다."""


def build_messages(history):
    """history: [{"role": "customer"|"staff", "text": str}] → API 메시지 (직원=user, 손님=assistant 발화는 요약해서 문맥으로)."""
    lines = []
    for h in history:
        who = "손님" if h["role"] == "customer" else "직원"
        lines.append(f"{who}: {h['text']}")
    convo = "\n".join(lines)
    return [{"role": "user", "content": f"[지금까지의 대화]\n{convo}\n\n직원의 마지막 말에 대해 다음 행동을 골라줘."}]


def respond(stage, satisfaction, history):
    """직원의 마지막 말에 대한 손님 반응. history의 마지막은 직원 말이어야 한다."""
    data, retries = call_tool(system_prompt(stage, satisfaction), build_messages(history), TOOL,
                              model_for("customer"), validate)
    raw = data["satisfaction_delta"]
    delta = max(-LOSS_CAP, min(GAIN_CAP[stage], raw))
    new_sat = max(0, min(100, satisfaction + delta))
    return {
        "action": data["action"],
        "delta": delta,
        "raw_delta": raw,
        "satisfaction": new_sat,
        "reason": data["reason"],
        "checks": data["checks"],
        "utterance": data["utterance"],
        "retries": retries,
    }


def outcome(result, staff_turns):
    """대화가 끝났는지와 결과를 정한다."""
    sat = result["satisfaction"]
    if sat >= PASS_LINE:
        return "pass", "손님이 만족하고 결제했어요. 단계 통과!"
    if sat <= 0:
        return "left", "손님이 화가 나서 나가버렸어요."
    if result["action"] == "매니저 찾기":
        return "manager", "손님이 매니저를 찾았어요. 이번 단계는 실패예요."
    if result["action"] == "결제하고 나가기":
        return "paid_low", f"손님이 결제는 했지만 만족도가 {PASS_LINE}점에 못 미쳐요."
    if staff_turns >= MAX_STAFF_TURNS:
        return "timeout", "대화가 길어져서 손님이 그냥 나갔어요."
    return None, None
