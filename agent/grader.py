"""채점 AI. 손님 역할을 하는 AI와 따로 둬서, 연기하는 쪽이 점수까지 매기지 않게 한다 (Multiagents)."""
from agent.customer import load_policy, STAGE_TITLES
from agent.llm import call_tool, model_for

LEVELS = ["좋음", "보통", "나쁨"]

TOOL = {
    "name": "grade_service",
    "description": "직원의 응대를 평가한다. 반드시 이 도구로만 답한다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "scores": {
                "type": "object",
                "properties": {
                    "empathy": {"type": "integer", "minimum": 1, "maximum": 5, "description": "공감·사과 (1단계는 질문에 정확히 답했는지)"},
                    "solution": {"type": "integer", "minimum": 1, "maximum": 5, "description": "구체적인 해결책"},
                    "tone": {"type": "integer", "minimum": 1, "maximum": 5, "description": "친절한 말투"},
                    "policy": {"type": "integer", "minimum": 1, "maximum": 5, "description": "매장 규정 준수"},
                },
                "required": ["empathy", "solution", "tone", "policy"],
            },
            "level": {"type": "string", "enum": LEVELS},
            "strengths": {"type": "array", "items": {"type": "string"}, "description": "잘한 점 1~2개, 직원이 실제로 한 말을 짧게 인용"},
            "improvements": {"type": "array", "items": {"type": "string"}, "description": "아쉬운 점 1~2개와 이렇게 말해보라는 예시 문장"},
        },
        "required": ["scores", "level", "strengths", "improvements"],
    },
}

SCORE_KEYS = ["공감·사과", "해결책", "말투", "규정 준수"]
KEY_MAP = {"empathy": "공감·사과", "solution": "해결책", "tone": "말투", "policy": "규정 준수"}


def validate(d):
    if d.get("level") not in LEVELS:
        return f"level은 {LEVELS} 중 하나"
    s = d.get("scores")
    if not isinstance(s, dict) or not all(isinstance(s.get(k), int) for k in KEY_MAP):
        return "scores 네 항목은 1~5 정수"
    if not isinstance(d.get("strengths"), list) or not isinstance(d.get("improvements"), list):
        return "strengths, improvements는 목록"
    return None


SYSTEM = f"""너는 카페 신입 교육 담당 매니저다. 직원과 손님의 대화를 보고 직원의 응대를 평가한다.
너는 손님 역할을 하지 않는다. 손님의 반응이 아니라 직원이 한 말 자체를 기준으로 평가한다.

[매장 규정]
{load_policy()}

[등급 기준]
- 좋음: 필요한 공감·사과, 구체적인 해결책, 친절한 말투, 규정 준수가 모두 있다.
- 보통: 큰 실수는 없지만 하나가 빠지거나 약하다 (예: 사과만 하고 해결책이 모호함, 해결은 했지만 딱딱함).
- 나쁨: 무례하거나, 손님 탓을 하거나, 규정을 어기거나, 해결책이 전혀 없다.
1단계(간단한 문의)에서는 사과가 필요 없으므로 질문에 정확히 답했는지를 공감·사과 대신 본다.
피드백은 신입 직원이 바로 써먹을 수 있게 짧고 구체적으로, 존댓말로 쓴다.
반드시 grade_service 도구로만 답한다."""


def grade(stage, history):
    lines = [f"{'손님' if h['role'] == 'customer' else '직원'}: {h['text']}" for h in history]
    msg = f"[{stage}단계: {STAGE_TITLES[stage]}]\n" + "\n".join(lines) + "\n\n직원의 응대를 평가해줘."
    data, _ = call_tool(SYSTEM, [{"role": "user", "content": msg}], TOOL, model_for("grader"), validate)
    data = dict(data)
    data["scores"] = {KEY_MAP[k]: v for k, v in data["scores"].items() if k in KEY_MAP}
    return data
