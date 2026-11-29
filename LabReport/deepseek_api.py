"""Shared DeepSeek configuration for the two reproduction runners."""

import os
import re
from functools import lru_cache
from pathlib import Path


def load_env():
    path = Path(__file__).with_name(".env")
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name.strip() in {"DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "MODEL_NAME", "TEMPERATURE"}:
                os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def model_settings():
    return os.getenv("MODEL_NAME", "deepseek-flash"), float(os.getenv("TEMPERATURE", "0"))


@lru_cache(maxsize=1)
def client():
    from openai import OpenAI

    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        raise SystemExit("请在 LabReport/.env 或环境变量中设置 DEEPSEEK_API_KEY")
    return OpenAI(api_key=key, base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                  timeout=120, max_retries=1)


def complete(prompt):
    from openai import APIError

    model, temperature = model_settings()
    try:
        reply = client().chat.completions.create(
            model=model, temperature=temperature, messages=[{"role": "user", "content": prompt}],
        )
    except APIError as exc:
        status = getattr(exc, "status_code", None)
        raise SystemExit(f"DeepSeek 请求失败 ({type(exc).__name__}, HTTP {status or '无状态码'})") from None
    return (reply.choices[0].message.content or "") if reply.choices else ""


def extract_code(text):
    match = re.search(r"```[ \t]*(?:python|py)?[ \t]*\r?\n?(.*?)```", text or "", re.DOTALL | re.IGNORECASE)
    return match.group(1) if match else (text or "")


load_env()
