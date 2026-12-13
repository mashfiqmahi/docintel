import os


class LLMTransientError(Exception):
    """Rate limit, timeout or 5xx: worth retrying."""


class LLMNotConfigured(Exception):
    pass


def _transient(e):
    code = getattr(e, "status_code", None)
    return (code in (408, 409, 429) or (isinstance(code, int) and code >= 500)
            or type(e).__name__ in ("APIConnectionError", "APITimeoutError", "Timeout", "ConnectionError"))


def complete(system, user, max_tokens=4000):
    provider = os.environ.get("LLM_PROVIDER", "").lower()
    key, model = os.environ.get("LLM_API_KEY", ""), os.environ.get("LLM_MODEL", "")
    if not (provider and key and model):
        raise LLMNotConfigured("LLM_PROVIDER, LLM_API_KEY and LLM_MODEL must be set")
    try:
        if provider == "anthropic":
            import anthropic
            c = anthropic.Anthropic(api_key=key, timeout=90, max_retries=0)
            kw = dict(model=model, max_tokens=max_tokens, system=system,
                      messages=[{"role": "user", "content": user}])
            try:
                r = c.messages.create(temperature=0, **kw)
            except anthropic.BadRequestError as e:
                if "temperature" not in str(e).lower():
                    raise
                r = c.messages.create(**kw)   # model rejects the temperature parameter
            return "".join(b.text for b in r.content if b.type == "text")
        from openai import OpenAI   # OpenAI-compatible: Gemini, Groq, OpenAI, Ollama
        c = OpenAI(api_key=key, base_url=os.environ.get("LLM_BASE_URL") or None, timeout=90, max_retries=0)
        r = c.chat.completions.create(
            model=model, temperature=0, max_tokens=max_tokens,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        return r.choices[0].message.content or ""
    except Exception as e:
        if _transient(e):
            raise LLMTransientError(str(e)[:300]) from e
        body = getattr(getattr(e, "response", None), "text", "")
        raise RuntimeError(f"{type(e).__name__}: {e} {body[:300]}") from e
        if _transient(e):
            raise LLMTransientError(str(e)[:300]) from e
        raise
