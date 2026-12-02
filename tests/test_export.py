"""Eksport: fayl ochiladi, savollar soni = kalitdagi javoblar soni, o‘quvchi nusxasida javob yo‘q."""
import random
import shutil

import pytest

from tests.conftest import run
from core.generate import engine, templates
from core.export import service as export
from core.export.docx_export import build_student, build_key


@pytest.fixture
def test_id(db, cfg, llm, textbook):
    tids = [t["id"] for t in db.topics(textbook)]
    b = engine.Builder(db, llm, cfg, textbook, tids, templates.MILLIY_DEFAULT, rng=random.Random(3), title="Sinov testi")
    run(b.run())
    return b.save_draft({"textbook_id": textbook, "topic_ids": tids, "subtitle": "1–4-mavzular"})


def test_docx_counts_and_no_answers(db, cfg, test_id, tmp_path):
    rows = db.test_questions(test_id)
    meta = {"title": "Sinov", "variant_no": 1}
    s = build_student(rows, meta, cfg, tmp_path / "t.docx")
    k = build_key(rows, meta, cfg, tmp_path / "k.docx")
    assert export.verify(s, k, rows, []) == []
    text = export._doc_text(s)
    assert "Javob: B" not in text and "JAVOBLAR" not in text
    assert "Milliy sertifikat" in export.Document(str(s)).sections[0].header.tables[0].cell(0, 0).text
    assert "Asror Boliyev" in export.Document(str(s)).sections[0].footer.tables[0].cell(0, 0).text


def test_verify_catches_mismatch(db, cfg, test_id, tmp_path):
    rows = db.test_questions(test_id)
    meta = {"title": "Sinov", "variant_no": 1}
    s = build_student(rows, meta, cfg, tmp_path / "t.docx")
    k = build_key(rows[:-3], meta, cfg, tmp_path / "k.docx")
    assert export.verify(s, k, rows, [])


@pytest.mark.skipif(not (shutil.which("soffice") or shutil.which("libreoffice")), reason="LibreOffice yo‘q")
def test_full_export_with_pdf(db, cfg, test_id, tmp_path):
    res = export.export(db, cfg, test_id, tmp_path)
    assert res["pdf"].exists() and res["key_pdf"].exists()
