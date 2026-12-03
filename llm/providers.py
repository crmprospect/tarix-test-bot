"""Anthropic (Claude), OpenAI va soxta (mock) provayderlar. SDK lar faqat kerak bo‘lganda yuklanadi."""
import json
import re

from .base import Provider, Usage


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, api_key: str, default_model: str = ""):
        import anthropic
        self.client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=0, timeout=600)
        self.default_model = default_model

    async def json_call(self, *, model, system, context, user, tool_name, schema, max_tokens, effort=""):
        sys_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        if context:
            sys_blocks.append({"type": "text", "text": context, "cache_control": {"type": "ephemeral"}})
        tool = {"name": tool_name, "description": "Natijani shu vosita orqali qaytaring.", "input_schema": schema}
        kw = dict(model=model, max_tokens=max_tokens, system=sys_blocks, tools=[tool],
                  tool_choice={"type": "tool", "name": tool_name},
                  messages=[{"role": "user", "content": user}])
        if max_tokens > 16000:
            async with self.client.messages.stream(**kw) as st:
                msg = await st.get_final_message()
        else:
            msg = await self.client.messages.create(**kw)
        u = msg.usage
        usage = Usage(getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0,
                      getattr(u, "cache_read_input_tokens", 0) or 0,
                      getattr(u, "cache_creation_input_tokens", 0) or 0)
        for b in msg.content:
            if getattr(b, "type", "") == "tool_use":
                return dict(b.input), usage
        raise ValueError("AI javobida natija topilmadi")


class OpenAIProvider(Provider):
    name = "openai"

    def __init__(self, api_key: str, default_model: str = "gpt-5"):
        import openai
        self.client = openai.AsyncOpenAI(api_key=api_key, max_retries=0, timeout=600)
        self.default_model = default_model

    async def json_call(self, *, model, system, context, user, tool_name, schema, max_tokens, effort=""):
        sys = system + ("\n\n" + context if context else "")
        sys += ("\n\nJavobni faqat JSON obyekt ko‘rinishida qaytaring. JSON sxemasi:\n"
                + json.dumps(schema, ensure_ascii=False))
        msgs = [{"role": "system", "content": sys}, {"role": "user", "content": user}]
        extra = {"reasoning_effort": effort} if effort and re.match(r"^(gpt-5|o\d)", model) else {}
        fmt = {"type": "json_schema", "json_schema": {"name": tool_name, "schema": schema, "strict": False}}
        try:
            txt, usage = await self._stream(model, msgs, max_tokens, extra, fmt)
        except Exception as e:      # eski modellar json_schema ni qo‘llamasa
            if "response_format" not in str(e) and "json_schema" not in str(e):
                raise
            txt, usage = await self._stream(model, msgs, max_tokens, extra, {"type": "json_object"})
        return json.loads(strip_code_fence(txt) or "{}"), usage

    async def _stream(self, model, msgs, max_tokens, extra, fmt):
        """Oqim (stream) rejimi: uzoq javoblarda shlyuz vaqti tugashi (504) bo‘lmaydi."""
        stream = await self.client.chat.completions.create(
            model=model, max_completion_tokens=max_tokens, messages=msgs, response_format=fmt,
            stream=True, stream_options={"include_usage": True}, **extra)
        parts, u = [], None
        async for ch in stream:
            if ch.choices and ch.choices[0].delta and ch.choices[0].delta.content:
                parts.append(ch.choices[0].delta.content)
            if getattr(ch, "usage", None):
                u = ch.usage
        cached = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0 if u else 0
        usage = Usage(((u.prompt_tokens or 0) - cached) if u else 0, (u.completion_tokens or 0) if u else 0, cached, 0)
        return "".join(parts), usage

    async def embed(self, texts, model):
        r = await self.client.embeddings.create(model=model, input=texts)
        return [d.embedding for d in r.data], Usage(r.usage.prompt_tokens or 0, 0)


class MockProvider(Provider):
    """Testlar uchun: handler(tool_name, system, user, context) -> dict."""
    name = "mock"

    def __init__(self, handler=None, embedder=None):
        self.handler = handler or (lambda *a: {})
        self.embedder = embedder
        self.calls: list[dict] = []
        self.default_model = "mock"

    async def json_call(self, *, model, system, context, user, tool_name, schema, max_tokens, effort=""):
        self.calls.append({"tool": tool_name, "user": user, "system": system, "context": context})
        res = self.handler(tool_name, system, user, context)
        if isinstance(res, Exception):
            raise res
        return res, Usage(len(user) // 4 + len(context or "") // 4, 200)

    async def embed(self, texts, model):
        if self.embedder is None:
            raise RuntimeError("no embedder")
        return [self.embedder(t) for t in texts], Usage(sum(len(t) for t in texts) // 4, 0)


def build(cfg, db):
    """Konfiguratsiya bo‘yicha LLM obyektini yig‘ish."""
    from .base import LLM
    main = fb = emb = None
    if cfg.llm_provider == "anthropic":
        main = AnthropicProvider(cfg.anthropic_key, cfg.gen_model)
        if cfg.openai_key:
            fb = OpenAIProvider(cfg.openai_key)
    else:
        main = OpenAIProvider(cfg.openai_key, cfg.gen_model)
        if cfg.anthropic_key:
            fb = AnthropicProvider(cfg.anthropic_key, "claude-sonnet-5-5")
    if cfg.embedding_provider == "openai" and cfg.openai_key:
        emb = main if isinstance(main, OpenAIProvider) else OpenAIProvider(cfg.openai_key)
    return LLM(cfg, db, main, fb, emb)


def strip_code_fence(s: str) -> str:
    return re.sub(r"^```(?:json)?|```$", "", s.strip()).strip()
