"""LLM 호출 한 곳에 모으기.

- 실제 모드: Anthropic API (키는 Streamlit secrets 또는 환경변수에서만 읽는다)
- 테스트 모드: 키가 없을 때 쓰는 규칙 기반 가짜 응답. 화면과 테스트 흐름을 키 없이 확인하는 용도.
"""
import os
import re

CUSTOMER_MODEL = "claude-haiku-5-5"
GRADER_MODEL = "claude-sonnet-5-5"


def _secret(name):
    try:
        import streamlit as st
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.environ.get(name)


def load_env():
    """로컬 실행 시 .env 읽기 (없으면 무시)."""
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass


def api_key():
    load_env()
    return _secret("ANTHROPIC_API_KEY")


def is_mock():
    return not api_key() or os.environ.get("CSS_MOCK") == "1"


class ToolCallError(Exception):
    pass


def call_tool(system, messages, tool, model, validate, max_retries=2):
    """도구 하나만 쓰도록 강제해서 호출하고, validate를 통과할 때까지 최대 max_retries번 다시 요청한다.

    반환: (입력 dict, 형식 오류로 다시 요청한 횟수)
    """
    if is_mock():
        from agent.mock import mock_tool_call
        return mock_tool_call(system, messages, tool), 0

    import anthropic
    client = anthropic.Anthropic(api_key=api_key())
    retries = 0
    msgs = list(messages)
    last_err = None
    for attempt in range(max_retries + 1):
        resp = client.messages.create(
            model=model,
            max_tokens=600,
            system=system,
            tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]},
            messages=msgs,
        )
        block = next((b for b in resp.content if b.type == "tool_use"), None)
        data = block.input if block is not None else None
        err = "도구 호출이 없음" if data is None else validate(data)
        if not err:
            return data, retries
        last_err = err
        retries += 1
        # 형식을 벗어나면 이유를 알려주고 다시 고르게 한다
        if block is not None:
            msgs = msgs + [
                {"role": "assistant", "content": [{"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                              "content": f"형식 오류: {err}. 규칙에 맞게 {tool['name']}를 다시 호출하세요."}]},
            ]
    raise ToolCallError(f"{max_retries}번 다시 요청해도 형식이 맞지 않음: {last_err}")


def text_has(text, words):
    return any(re.search(w, text) for w in words)
