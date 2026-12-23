"""Assistant (phase 181): connection to a language model.

Any server that speaks the OpenAI "chat completions" format works: llama.cpp,
Ollama, LM Studio, vLLM, or a hosted API. Servers differ in which optional
fields they accept, so a refused field is dropped once and the working
combination is remembered per address + model.
"""
import json
import logging
import re
import threading
import time

import requests

from ..core import outbound
from ..core.app_settings import get_bool_setting, get_int_setting, set_setting
from ..core.security import decrypt_secret, encrypt_secret
from ..models import AppSetting

logger = logging.getLogger("assistant")

MAX_TOKENS = 500
_variants = {}                     # (url, model) -> set of dropped options
_lock = threading.Lock()


class LlmError(Exception):
    """Short Turkish text for the user; never holds the key."""


# ---------- settings ----------
def _get(db, key, default=""):
    r = db.query(AppSetting).filter_by(key="assistant_" + key).first()
    return r.value if r and r.value is not None else default


def config(db) -> dict:
    enc = _get(db, "key")
    try:
        key = decrypt_secret(enc) if enc else ""
    except Exception:              # ENCRYPTION_KEY changed
        key = ""
    return {"enabled": get_bool_setting(db, "assistant_enabled", False), "url": _get(db, "url"),
            "model": _get(db, "model"), "key": key, "proxy": _get(db, "proxy"),
            "timeout": get_int_setting(db, "assistant_timeout", 180),
            "verify_tls": get_bool_setting(db, "assistant_verify_tls", True)}


def public(cfg: dict) -> dict:
    return {**{k: v for k, v in cfg.items() if k != "key"}, "has_key": bool(cfg["key"])}


def merged(cfg: dict, form: dict) -> dict:
    """Stored settings + form values (an empty key keeps the stored one, but
    only for the same address - a key never travels to a new server)."""
    out = dict(cfg)
    for k in ("url", "model", "proxy"):
        if k in form:
            out[k] = str(form[k] or "").strip()
            if len(out[k]) > 400 or any(c in out[k] for c in "\r\n"):
                raise ValueError("Geçersiz değer")
    out["url"] = re.sub(r"/chat/completions/?$", "", out["url"]).rstrip("/")
    for k in ("url", "proxy"):
        if out[k] and not re.match(r"https?://[^/\s]+", out[k], re.I):
            raise ValueError("Adres http:// ya da https:// ile başlamalı")
    if out["url"] != cfg["url"]:
        out["key"] = ""
    if form.get("clear_key"):
        out["key"] = ""
    key = str(form.get("key") or "").strip()
    if key:
        if len(key) > 250 or any(c in key for c in "\r\n"):
            raise ValueError("API anahtarı geçersiz")
        out["key"] = key
    if "timeout" in form:
        try:
            out["timeout"] = int(form["timeout"])
        except (TypeError, ValueError):
            raise ValueError("Zaman aşımı sayı olmalı")
        if not 10 <= out["timeout"] <= 900:
            raise ValueError("Zaman aşımı 10-900 saniye arası olmalı")
    for k in ("enabled", "verify_tls"):
        if k in form:
            out[k] = bool(form[k])
    if out["enabled"] and not (out["url"] and out["model"]):
        raise ValueError("Adres ve model adı gerekli")
    return out


def save(db, cfg: dict) -> None:
    for k in ("url", "model", "proxy", "timeout"):
        set_setting(db, "assistant_" + k, cfg[k])
    for k in ("enabled", "verify_tls"):
        set_setting(db, "assistant_" + k, "1" if cfg[k] else "0")
    set_setting(db, "assistant_key", encrypt_secret(cfg["key"]) if cfg["key"] else "")
    with _lock:
        _variants.clear()


# ---------- HTTP ----------
def _http(cfg: dict, method: str, path: str, timeout, **kw):
    head = {"Authorization": "Bearer " + cfg["key"]} if cfg["key"] else {}
    try:
        with requests.Session() as s:
            s.trust_env = False
            if cfg["proxy"]:
                s.proxies = {"http": cfg["proxy"], "https": cfg["proxy"]}
            return s.request(method, cfg["url"] + path, headers=head, timeout=(10, timeout), allow_redirects=False,
                             verify=outbound.verify() if cfg["verify_tls"] else False, **kw)
    except requests.exceptions.SSLError:
        raise LlmError("TLS sertifikası doğrulanamadı. Şirket kök sertifikasını Yönetim → Zafiyet Verisi → "
                       "Şirket sertifikası'ndan yükleyin.")
    except requests.exceptions.ConnectTimeout:
        raise LlmError("Model sunucusuna bağlanılamadı (zaman aşımı).")
    except requests.exceptions.Timeout:
        raise LlmError(f"Model {timeout} saniyede cevap vermedi. Daha küçük bir model seçin ya da süreyi artırın.")
    except requests.exceptions.ProxyError:
        raise LlmError("Proxy bağlantıyı reddetti.")
    except requests.exceptions.ConnectionError:
        raise LlmError("Model sunucusuna bağlanılamadı. Adres doğru mu, sunucu çalışıyor mu?")
    except requests.exceptions.RequestException as exc:
        raise LlmError(f"İstek gönderilemedi ({type(exc).__name__}).")


def _error_text(r) -> str:
    try:
        d = r.json()
        d = d[0] if isinstance(d, list) and d else d
        e = d.get("error", d.get("detail", d.get("message", "")))
        return str(e.get("message", "") if isinstance(e, dict) else e)[:300]
    except (ValueError, AttributeError):
        return ""


def _raise(r):
    text = _error_text(r)
    if r.status_code in (401, 403):
        raise LlmError("API anahtarı kabul edilmedi.")
    if r.status_code == 404:
        raise LlmError("Adres ya da model bulunamadı (404)" + (f": {text}" if text else ". Adres genelde /v1 ile biter."))
    if r.status_code == 429:
        raise LlmError("Sağlayıcının kullanım sınırına ulaşıldı (429).")
    if r.status_code == 503:
        raise LlmError("Model henüz yükleniyor ya da sunucu meşgul (503). Biraz sonra yeniden deneyin.")
    raise LlmError(f"Model sunucusu hata verdi (HTTP {r.status_code})" + (f": {text}" if text else ""))


def list_models(cfg: dict) -> list:
    r = _http(cfg, "GET", "/models", 15)
    if r.status_code != 200:
        _raise(r)
    try:
        return sorted({str(m["id"]) for m in r.json().get("data") or [] if m.get("id")})[:300]
    except (ValueError, AttributeError, TypeError, KeyError):
        raise LlmError("Bu adres OpenAI uyumlu bir model listesi vermedi. Adres genelde /v1 ile biter.")


def _payload(cfg, messages, schema, off: set) -> dict:
    p = {"model": cfg["model"], "messages": messages, "stream": False}
    p["max_completion_tokens" if "max_tokens" in off else "max_tokens"] = MAX_TOKENS
    if "temperature" not in off:
        p["temperature"] = 0
    if "thinking" not in off:                # local reasoning models: answer directly
        p["chat_template_kwargs"] = {"enable_thinking": False}
    if "schema" not in off:
        p["response_format"] = {"type": "json_schema",
                                "json_schema": {"name": "plan", "strict": True, "schema": schema}}
    elif "json" not in off:
        p["response_format"] = {"type": "json_object"}
    return p


def _refused(text: str, off: set):
    """Which optional field does this 400 complain about?"""
    s = text.lower()
    for word, opt in (("chat_template_kwargs", "thinking"), ("max_tokens", "max_tokens"), ("temperature", "temperature")):
        if word in s and opt not in off:
            return opt
    if re.search(r"response_format|schema|grammar|json", s):
        return "schema" if "schema" not in off else "json" if "json" not in off else None
    # an unspecific refusal: give up the options one by one, least useful first
    return next((o for o in ("thinking", "schema", "json", "temperature") if o not in off), None)


def complete(cfg: dict, messages: list, schema: dict) -> dict:
    """One answer -> {"text", "seconds", "tokens_in", "tokens_out", "tps"}."""
    key = (cfg["url"], cfg["model"])
    with _lock:
        off = set(_variants.get(key, ()))
    t0 = time.monotonic()
    while True:
        r = _http(cfg, "POST", "/chat/completions", cfg["timeout"], json=_payload(cfg, messages, schema, off))
        if r.status_code in (400, 422):
            opt = _refused(_error_text(r), off)
            if opt:
                logger.info("Model server refused option '%s', retrying without it", opt)
                off.add(opt)
                continue
        if r.status_code != 200:
            _raise(r)
        break
    with _lock:
        _variants[key] = frozenset(off)
    try:
        d = r.json()
        text = d["choices"][0]["message"].get("content") or ""
        if isinstance(text, list):
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise LlmError("Model sunucusunun cevabı anlaşılamadı.")
    usage, tim = d.get("usage") or {}, d.get("timings") or {}
    return {"text": text, "seconds": round(time.monotonic() - t0, 1), "tokens_in": usage.get("prompt_tokens"),
            "tokens_out": usage.get("completion_tokens"), "tps": tim.get("predicted_per_second")}


def extract_json(text: str) -> dict:
    """First JSON object in the answer; reasoning and code fences are skipped."""
    text = re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S)
    dec, i = json.JSONDecoder(), text.find("{")
    while i != -1:
        try:
            v, _ = dec.raw_decode(text[i:])
            if isinstance(v, dict):
                return v
        except ValueError:
            pass
        i = text.find("{", i + 1)
    raise LlmError("Model beklenen biçimde cevap vermedi. Soruyu farklı yazmayı deneyin.")
