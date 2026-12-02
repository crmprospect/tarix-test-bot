"""Savol sxemasi (AI shu sxemada javob qaytaradi) va pydantic tekshiruvi."""
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from core.generate.templates import TYPES

DIFFS = ("oson", "o‘rta", "qiyin")


class Question(BaseModel):
    slot: int = 0
    type: str
    difficulty: str = "o‘rta"
    stem: str = ""
    options: dict[str, str] = Field(default_factory=dict)
    answer: str = ""
    extra: dict[str, Any] = Field(default_factory=dict)
    fact_ids: list[int] = Field(default_factory=list)
    source_pages: list[int] = Field(default_factory=list)
    explanation: str = ""

    @field_validator("type")
    @classmethod
    def _t(cls, v):
        if v not in TYPES:
            raise ValueError(f"noma’lum savol turi: {v}")
        return v

    @field_validator("difficulty")
    @classmethod
    def _d(cls, v):
        v = (v or "").replace("'", "‘").replace("’", "‘")
        return v if v in DIFFS else "o‘rta"

    @field_validator("options", mode="before")
    @classmethod
    def _o(cls, v):
        if not v:
            return {}
        return {str(k).strip().upper().rstrip(")"): str(x).strip() for k, x in dict(v).items()}

    @field_validator("answer", mode="before")
    @classmethod
    def _a(cls, v):
        return str(v or "").strip()

    @field_validator("fact_ids", "source_pages", mode="before")
    @classmethod
    def _ints(cls, v):
        out = []
        for x in v or []:
            try:
                out.append(int(str(x).lstrip("Ff")))
            except ValueError:
                pass
        return out


GEN_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "slot": {"type": "integer", "description": "O‘rin raqami (so‘rovdagi)"},
            "type": {"type": "string", "enum": list(TYPES)},
            "difficulty": {"type": "string", "enum": list(DIFFS)},
            "stem": {"type": "string"},
            "options": {"type": "object", "description": "{\"A\":…,\"B\":…,\"C\":…,\"D\":…}; ochiq va list_block da bo‘sh"},
            "answer": {"type": "string"},
            "extra": {"type": "object"},
            "fact_ids": {"type": "array", "items": {"type": "integer"}},
            "source_pages": {"type": "array", "items": {"type": "integer"}},
            "explanation": {"type": "string"},
        },
        "required": ["slot", "type", "difficulty", "stem", "options", "answer", "extra", "fact_ids",
                     "source_pages", "explanation"]}}},
    "required": ["questions"],
}

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {"results": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "id": {"type": "integer"},
            "answer": {"type": "string", "description": "Yopiq savolda harf; list_block da «A,C,E» (uchala javob)"},
            "verdicts": {"type": "object", "description": "{\"A\":\"to‘g‘ri\",\"B\":\"noto‘g‘ri\",…}"},
            "open_answers": {"type": "array", "items": {"type": "string"}},
            "outside_info": {"type": "boolean"},
            "ambiguous": {"type": "boolean"},
            "comment": {"type": "string"},
        },
        "required": ["id", "answer", "verdicts", "outside_info", "ambiguous"]}}},
    "required": ["results"],
}

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"pairs": {"type": "array", "items": {
        "type": "object", "properties": {"id": {"type": "integer"}, "same": {"type": "boolean"}},
        "required": ["id", "same"]}}},
    "required": ["pairs"],
}


def parse(raw: dict) -> tuple[Optional[Question], str]:
    try:
        return Question(**raw), ""
    except ValidationError as e:
        return None, "sxema: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])
    except Exception as e:
        return None, f"sxema: {e}"


def answer_text(q: dict) -> str:
    """To‘g‘ri javob matni (takrorlanmaslik va oshkor bo‘lish tekshiruvi uchun)."""
    t, ex = q["type"], q.get("extra") or {}
    if t == "open_ab":
        return f"{ex.get('answer_a', '')} {ex.get('answer_b', '')}"
    if t == "short_answer":
        return q.get("answer", "")
    if t == "list_block":
        items = ex.get("list_items") or {}
        return " ".join(items.get(s.get("answer", ""), "") for s in ex.get("sub", []))
    return (q.get("options") or {}).get(q.get("answer", ""), "")


def full_text(q: dict) -> str:
    """Savolning o‘quvchi ko‘radigan butun matni."""
    ex = q.get("extra") or {}
    parts = [q.get("stem", ""), ex.get("description", ""), ex.get("source_excerpt", ""), ex.get("intro", ""),
             ex.get("a", ""), ex.get("b", "")]
    for k in ("statements", "left", "right", "sequence_items"):
        parts += [str(x) for x in ex.get(k) or []]
    v = ex.get("venn") or {}
    parts += [v.get("left", ""), v.get("right", "")] + [str(x) for x in v.get("items") or []]
    tb = ex.get("table") or {}
    for row in tb.get("rows") or []:
        parts += [str(c) for c in row]
    parts += [str(x) for x in (ex.get("list_items") or {}).values()]
    parts += [s.get("stem", "") for s in ex.get("sub") or []]
    parts += list((q.get("options") or {}).values())
    return "\n".join(p for p in parts if p)


def stem_text(q: dict) -> str:
    """Takrorlanmaslik uchun: savol + to‘g‘ri javob (chalg‘ituvchilarsiz)."""
    ex = q.get("extra") or {}
    parts = [q.get("stem", ""), ex.get("description", ""), ex.get("intro", ""), ex.get("a", ""), ex.get("b", "")]
    parts += [str(x) for x in ex.get("statements") or []] + [str(x) for x in ex.get("left") or []]
    parts += [str(x) for x in ex.get("sequence_items") or []]
    parts += [s.get("stem", "") for s in ex.get("sub") or []]
    parts.append(answer_text(q))
    return " ".join(p for p in parts if p)
