"""Вызов LLM, доступных в РФ. Только стандартная библиотека Python.

Провайдеры (OpenAI-совместимый формат chat/completions):
  yandex   — Yandex AI Studio: Alice AI LLM, YandexGPT, Qwen, DeepSeek, GLM
  gigachat — GigaChat API (Сбер)
  cloudru  — Cloud.ru Evolution Foundation Models: Qwen, DeepSeek, GLM, Kimi, GigaChat
  openai   — любой OpenAI-совместимый сервер (локальный Ollama, LM Studio, vLLM)

Настройка — переменные окружения, файл .env в текущей папке (см. .env.example)
или связка ключей macOS (scripts/nirkit-keychain.sh, сервис «nirkit»).
"""
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

PROVIDERS = {
    "yandex": {
        "base": "https://ai.api.cloud.yandex.net/v1",
        "model": "aliceai-llm-flash",
        "env": ["YANDEX_API_KEY", "YANDEX_FOLDER_ID"],
        "doc": "https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/generation/models",
    },
    "gigachat": {
        "base": "https://api.giga.chat/v1",
        "oauth": "https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
        "model": "GigaChat-2-Max",
        "env": ["GIGACHAT_AUTH_KEY"],
        "doc": "https://developers.sber.ru/docs/ru/gigachat/api/reference/rest/gigachat-api",
    },
    "cloudru": {
        "base": "https://foundation-models.api.cloud.ru/v1",
        "model": "Qwen/Qwen3.5-397B-A17B",
        "env": ["CLOUDRU_API_KEY"],
        "doc": "https://cloud.ru/docs/foundation-models/ug/topics/overview__available__models",
    },
    "openai": {
        "base": None,
        "model": None,
        "env": ["NIRKIT_BASE_URL", "NIRKIT_MODEL"],
        "doc": "любой OpenAI-совместимый сервер",
    },
}


class LLMError(RuntimeError):
    pass


# Статистика последнего вызова chat(): модель, токены, время. Нужна для сравнения моделей.
LAST_STATS = {}


KEYCHAIN_SERVICE = "nirkit"
KEYCHAIN_VARS = [
    "YANDEX_API_KEY", "YANDEX_FOLDER_ID",
    "GIGACHAT_AUTH_KEY", "CLOUDRU_API_KEY", "NIRKIT_API_KEY",
]


def load_keychain(names=KEYCHAIN_VARS):
    """Подставляет незаданные переменные из связки ключей macOS. Значения не выводятся."""
    if sys.platform != "darwin":
        return
    for name in names:
        if os.environ.get(name):
            continue
        try:
            r = subprocess.run(
                ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", name, "-w"],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return
        if r.returncode == 0 and r.stdout.strip():
            os.environ[name] = r.stdout.strip()


def load_dotenv(path=".env"):
    """Читает .env, затем добирает незаданное из связки ключей macOS."""
    p = Path(path)
    if p.exists():
        _read_dotenv(p)
    load_keychain()


def _read_dotenv(p):
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$", line)
        if m and not os.environ.get(m.group(1)) and m.group(2).strip("'\""):
            os.environ[m.group(1)] = m.group(2).strip("'\"")


def _ssl_context(cafile=None):
    ctx = ssl.create_default_context()
    if cafile:
        ctx.load_verify_locations(cafile=cafile)
    return ctx


def _post(url, headers, payload, ctx, form=False, timeout=180):
    data = (urllib.parse.urlencode(payload) if form else json.dumps(payload)).encode()
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "ignore")[:400]
            if e.code == 429 and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise LLMError(f"HTTP {e.code} от {url}: {body}") from None
        except ssl.SSLError as e:
            raise LLMError(
                f"Ошибка TLS ({e}). Для GigaChat нужен корневой сертификат НУЦ Минцифры: "
                "скачайте с https://www.gosuslugi.ru/crt и укажите путь в GIGACHAT_CA_BUNDLE."
            ) from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, ssl.SSLError):
                raise LLMError(
                    "Ошибка TLS. Для GigaChat нужен корневой сертификат НУЦ Минцифры: "
                    "скачайте с https://www.gosuslugi.ru/crt и укажите путь в GIGACHAT_CA_BUNDLE."
                ) from None
            raise LLMError(f"Сеть: {e.reason}") from None
    raise LLMError("Превышен лимит запросов (429)")


_giga_token = {"value": None, "until": 0}


def _gigachat_token(ctx):
    if _giga_token["value"] and time.time() < _giga_token["until"]:
        return _giga_token["value"]
    key = os.environ["GIGACHAT_AUTH_KEY"]
    resp = _post(
        PROVIDERS["gigachat"]["oauth"],
        {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
         "RqUID": str(uuid.uuid4()), "Authorization": f"Basic {key}"},
        {"scope": os.environ.get("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")},
        ctx, form=True, timeout=60,
    )
    _giga_token["value"] = resp["access_token"]
    _giga_token["until"] = time.time() + 25 * 60  # токен живёт 30 минут
    return _giga_token["value"]


def configured(provider):
    return all(os.environ.get(k) for k in PROVIDERS[provider]["env"])


def chat(messages, provider="yandex", model=None, temperature=0.2, max_tokens=4000):
    if provider not in PROVIDERS:
        raise LLMError(f"Неизвестный провайдер {provider}. Доступны: {', '.join(PROVIDERS)}")
    if not configured(provider):
        need = ", ".join(PROVIDERS[provider]["env"])
        raise LLMError(f"Не заданы переменные {need}. См. docs/llm-setup.md")
    cfg = PROVIDERS[provider]
    explicit_model = model
    model = model or os.environ.get(f"{provider.upper()}_MODEL") or cfg["model"]
    ctx = _ssl_context()
    headers = {"Content-Type": "application/json", "Accept": "application/json"}

    if provider == "yandex":
        folder = os.environ["YANDEX_FOLDER_ID"]
        headers["Authorization"] = f"Api-Key {os.environ['YANDEX_API_KEY']}"
        headers["OpenAI-Project"] = folder
        if not model.startswith("gpt://"):
            model = f"gpt://{folder}/{model}"
        base = cfg["base"]
    elif provider == "gigachat":
        ctx = _ssl_context(os.environ.get("GIGACHAT_CA_BUNDLE"))
        headers["Authorization"] = f"Bearer {_gigachat_token(ctx)}"
        base = os.environ.get("GIGACHAT_BASE_URL", cfg["base"])
    elif provider == "cloudru":
        headers["Authorization"] = f"Bearer {os.environ['CLOUDRU_API_KEY']}"
        base = cfg["base"]
    else:
        base = os.environ["NIRKIT_BASE_URL"].rstrip("/")
        model = explicit_model or os.environ["NIRKIT_MODEL"]
        if os.environ.get("NIRKIT_API_KEY"):
            headers["Authorization"] = f"Bearer {os.environ['NIRKIT_API_KEY']}"

    payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    LAST_STATS.clear()
    LAST_STATS.update(provider=provider, model=model.split("/", 3)[-1] if model.startswith("gpt://") else model,
                      input_chars=sum(len(m.get("content", "")) for m in messages))
    t0 = time.monotonic()
    resp = _post(f"{base}/chat/completions", headers, payload, ctx)
    usage = resp.get("usage") or {} if isinstance(resp, dict) else {}
    LAST_STATS.update(seconds=round(time.monotonic() - t0, 1),
                      prompt_tokens=usage.get("prompt_tokens"),
                      completion_tokens=usage.get("completion_tokens"),
                      total_tokens=usage.get("total_tokens"),
                      finish_reason=(resp.get("choices") or [{}])[0].get("finish_reason") if isinstance(resp, dict) else None)
    try:
        text = resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise LLMError(f"Неожиданный ответ: {json.dumps(resp, ensure_ascii=False)[:400]}") from None
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if not text:
        raise LLMError(f"Пустой ответ модели (finish_reason={LAST_STATS.get('finish_reason')}). "
                       "Рассуждающей модели может не хватить max_tokens на ответ.")
    return text

