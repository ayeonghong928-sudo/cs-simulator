"""LLM 호출을 한 곳에 모은다.

- Gemini 모드: GEMINI_API_KEY가 있으면 사용 (무료 등급으로 동작하도록 요청 간격을 조절)
- Claude 모드: ANTHROPIC_API_KEY가 있으면 사용
- 테스트 모드: 키가 없을 때 쓰는 규칙 기반 가짜 응답. 화면과 테스트 흐름을 키 없이 확인하는 용도.
키는 Streamlit secrets 또는 환경변수(.env)에서만 읽는다. 코드에는 쓰지 않는다.
"""
import os
import re
import threading
import time


def _secret(name):
    try:
        import streamlit as st
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.environ.get(name)


def load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass


load_env()


def provider():
    if os.environ.get("CSS_MOCK") == "1":
        return "mock"
    if _secret("GEMINI_API_KEY"):
        return "gemini"
    if _secret("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "mock"


def is_mock():
    return provider() == "mock"


DEFAULT_MODELS = {
    "gemini": ("gemini-3.1-flash-lite", "gemini-3.1-flash-lite"),
    "anthropic": ("claude-haiku-5-5", "claude-sonnet-5-5"),
    "mock": ("테스트 모드", "테스트 모드"),
}


def model_for(role):
    """role: 'customer' 또는 'grader'. secrets의 CUSTOMER_MODEL / GRADER_MODEL로 바꿀 수 있다."""
    p = provider()
    default = DEFAULT_MODELS[p][0 if role == "customer" else 1]
    if p == "mock":
        return default
    return _secret("CUSTOMER_MODEL" if role == "customer" else "GRADER_MODEL") or default


class ToolCallError(Exception):
    pass


# ---------- 무료 등급 보호: 분당 요청 수 제한 ----------
_lock = threading.Lock()
_last = [0.0]


def _throttle():
    if provider() != "gemini":
        return
    rpm = float(_secret("GEMINI_RPM") or 10)
    gap = 60.0 / rpm
    with _lock:
        wait = _last[0] + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()


def _with_backoff(fn):
    """요청 한도(429)나 일시 오류면 잠깐 기다렸다가 다시 시도한다."""
    delays = [5, 15, 30, 60]
    for i in range(len(delays) + 1):
        try:
            _throttle()
            return fn()
        except Exception as e:
            msg = str(e)
            transient = any(s in msg for s in ("429", "RESOURCE_EXHAUSTED", "rate_limit", "overloaded", "503", "529", "UNAVAILABLE"))
            if not transient or i == len(delays):
                raise
            time.sleep(delays[i])


def _intify(x):
    """Gemini는 정수를 20.0처럼 돌려줄 때가 있어서 정수로 바꾼다."""
    if isinstance(x, float) and x.is_integer():
        return int(x)
    if isinstance(x, dict):
        return {k: _intify(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_intify(v) for v in x]
    return x


def call_tool(system, messages, tool, model, validate, max_retries=2):
    """도구 하나만 쓰도록 강제해서 호출하고, validate를 통과할 때까지 최대 max_retries번 다시 요청한다.

    messages: [{"role": "user", "content": str}]
    반환: (입력 dict, 형식 오류로 다시 요청한 횟수)
    """
    p = provider()
    if p == "mock":
        from agent.mock import mock_tool_call
        return mock_tool_call(system, messages, tool), 0
    if p == "gemini":
        return _call_gemini(system, messages, tool, model, validate, max_retries)
    return _call_anthropic(system, messages, tool, model, validate, max_retries)


def _call_anthropic(system, messages, tool, model, validate, max_retries):
    import anthropic
    client = anthropic.Anthropic(api_key=_secret("ANTHROPIC_API_KEY"))
    msgs = list(messages)
    last_err = None
    for attempt in range(max_retries + 1):
        resp = _with_backoff(lambda: client.messages.create(
            model=model, max_tokens=600, system=system, tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]}, messages=msgs))
        block = next((b for b in resp.content if b.type == "tool_use"), None)
        data = _intify(block.input) if block is not None else None
        err = "도구 호출이 없음" if data is None else validate(data)
        if not err:
            return data, attempt
        last_err = err
        if block is not None:
            msgs = msgs + [
                {"role": "assistant", "content": [{"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                              "content": f"형식 오류: {err}. 규칙에 맞게 {tool['name']}를 다시 호출하세요."}]},
            ]
    raise ToolCallError(f"{max_retries}번 다시 요청해도 형식이 맞지 않음: {last_err}")


def _call_gemini(system, messages, tool, model, validate, max_retries):
    from google import genai
    from google.genai import types
    base = os.environ.get("GEMINI_BASE_URL")
    client = genai.Client(api_key=_secret("GEMINI_API_KEY"),
                          http_options=types.HttpOptions(base_url=base) if base else None)
    fd = types.FunctionDeclaration(name=tool["name"], description=tool["description"],
                                   parameters_json_schema=tool["input_schema"])
    config = types.GenerateContentConfig(
        system_instruction=system,
        tools=[types.Tool(function_declarations=[fd])],
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
            mode="ANY", allowed_function_names=[tool["name"]])),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents = [types.Content(role="user", parts=[types.Part(text=m["content"])]) for m in messages]
    last_err = None
    for attempt in range(max_retries + 1):
        resp = _with_backoff(lambda: client.models.generate_content(model=model, contents=contents, config=config))
        calls = resp.function_calls or []
        data = _intify(dict(calls[0].args)) if calls else None
        err = "도구 호출이 없음" if data is None else validate(data)
        if not err:
            return data, attempt
        last_err = err
        if calls:
            contents = contents + [
                resp.candidates[0].content,
                types.Content(role="user", parts=[types.Part.from_function_response(
                    name=tool["name"], response={"error": f"형식 오류: {err}. 규칙에 맞게 다시 호출하세요."})]),
            ]
        else:
            contents = contents + [types.Content(role="user", parts=[types.Part(
                text=f"반드시 {tool['name']} 도구를 호출해서 답하세요.")])]
    raise ToolCallError(f"{max_retries}번 다시 요청해도 형식이 맞지 않음: {last_err}")


def text_has(text, words):
    return any(re.search(w, text) for w in words)
