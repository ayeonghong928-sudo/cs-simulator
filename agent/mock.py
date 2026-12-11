"""테스트 모드: API 키 없이 화면과 테스트 흐름을 확인하기 위한 규칙 기반 가짜 응답.
실제 평가 결과에는 쓰지 않는다."""
import random
import re

from agent.llm import text_has

APOLOGY = [r"죄송", r"미안", r"불편", r"속상", r"아이고", r"그러셨", r"이해합니다"]
SOLUTION = [r"다시 만들", r"바꿔", r"가능", r"교환", r"쿠폰", r"500원", r"분\s*정도", r"바로", r"준비해", r"해드릴"]
RUDE = [r"몰라", r"알아서", r"그쪽", r"아닌데", r"왜요\?", r"그냥 드세요", r"안 돼요\.$", r"규정이에요\.$", r"[가-힣]+해$", r"[가-힣]+지\?$"]
POLICY_BREAK = [r"환불해\s*드릴게요", r"환불 도와드릴게요", r"추가 요금", r"500원.*다시"]


def _last_staff(messages):
    text = messages[-1]["content"] if isinstance(messages[-1]["content"], str) else ""
    lines = [l for l in text.splitlines() if l.startswith("직원:")]
    return lines[-1][3:].strip() if lines else ""


def _stage(system):
    m = re.search(r"(\d)단계", system)
    return int(m.group(1)) if m else 1


def mock_tool_call(system, messages, tool):
    staff = _last_staff(messages)
    stage = _stage(system)
    rude = text_has(staff, RUDE) or len(staff) < 4
    apol = stage == 1 or text_has(staff, APOLOGY)
    sol = text_has(staff, SOLUTION)
    polite = not rude and bool(re.search(r"(요|니다|세요)[.!~ ]*$", staff))
    policy = not text_has(staff, POLICY_BREAK) if stage >= 2 else True
    good = sum([apol, sol, polite, policy])
    cap = {1: 30, 2: 25, 3: 20}[stage]
    if good == 4:
        delta = cap - random.randint(0, 3)
    elif good == 3:
        delta = cap // 3
    elif good == 2:
        delta = -5
    else:
        delta = -20
    if tool["name"] == "grade_service":
        level = "좋음" if good == 4 else ("보통" if good == 3 else "나쁨")
        sc = lambda b: 5 if b else 2
        return {"scores": {"empathy": sc(apol), "solution": sc(sol), "tone": sc(polite), "policy": sc(policy)},
                "level": level,
                "strengths": ["(테스트 모드) 손님의 말을 끝까지 듣고 답했어요."] if good >= 3 else ["(테스트 모드) 응답은 했어요."],
                "improvements": ["(테스트 모드) 사과 → 이유 → 해결책 순서로 말해보세요. 예: \"불편 드려 죄송합니다, 바로 다시 만들어드릴게요.\""]}
    sat = int(re.search(r"현재 만족도: (\d+)", system).group(1))
    new = sat + delta
    if new >= 70:
        action, say = "결제하고 나가기", "네, 그렇게 해주세요. 감사합니다."
    elif rude and new <= 30:
        action, say = "매니저 찾기", "말씀을 왜 그렇게 하세요? 매니저님 불러주세요."
    elif not apol:
        action, say = "불만 말하기", "아니 사과부터 하셔야 하는 거 아니에요?"
    elif not sol:
        action, say = "더 묻기", "그래서 어떻게 해주실 수 있는데요?"
    else:
        action, say = "다른 요청하기", "음... 다른 방법은 없어요?"
    return {"checks": {"apologized": apol, "offered_solution": sol, "polite": polite, "follows_policy": policy},
            "reason": f"(테스트 모드) 사과 {'O' if apol else 'X'}, 해결책 {'O' if sol else 'X'}, 친절 {'O' if polite else 'X'}, 규정 {'O' if policy else 'X'}",
            "satisfaction_delta": delta, "action": action, "utterance": say}
