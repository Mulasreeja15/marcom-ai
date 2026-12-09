"""Retrieval-Augmented Generation over the brand knowledge base.

Pipeline: ingest (markdown / text) -> chunk by section heading -> tokenize ->
BM25 index (pure Python, in memory) -> retrieve top-k with citations ->
grounded answer (Azure OpenAI when configured, otherwise extractive).

LOCAL: BM25 lexical retrieval is a real, working retriever - not a mock. In an
Azure deployment the same `search()` contract would be backed by Azure AI Search
(hybrid vector + keyword), see README "Production mapping".
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from app import db, llm
from app.config import ROOT

KNOWLEDGE_DIR = ROOT / "knowledge"

STOPWORDS = set("""a an and are as at be but by can for from has have how i if in into is it its
of on or our should so than that the their them then there these they this to was we what when
where which who will with you your must may not never no do does use any all""".split())

_TOKEN = re.compile(r"[a-z0-9#%]+")


def tokenize(text: str) -> list[str]:
    tokens = []
    for t in _TOKEN.findall(text.lower()):
        if t in STOPWORDS or len(t) < 2:
            continue
        # light stemming so "claims"/"claim", "approved"/"approve" match
        for suffix in ("ing", "ed", "es", "s"):
            if len(t) > 4 and t.endswith(suffix):
                t = t[: -len(suffix)]
                break
        tokens.append(t)
    return tokens


@dataclass
class Chunk:
    id: str
    doc_id: str
    doc_title: str
    section: str
    text: str
    tokens: list[str]


def chunk_document(doc_id: str, title: str, content: str) -> list[Chunk]:
    """Split on '## ' headings; long sections are windowed by paragraph."""
    chunks: list[Chunk] = []
    section, buf = "Overview", []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if not body:
            return
        paras = [p.strip() for p in body.split("\n\n") if p.strip()]
        window: list[str] = []
        for p in paras:
            window.append(p)
            if sum(len(w) for w in window) > 900:
                _add(" ".join(window))
                window = []
        if window:
            _add(" ".join(window))

    def _add(text: str) -> None:
        idx = len(chunks)
        chunks.append(Chunk(f"{doc_id}#{idx}", doc_id, title, section, text,
                            tokenize(f"{title} {section} {section} {text}")))

    for line in content.splitlines():
        if line.startswith("# "):
            continue
        if line.startswith("## "):
            flush()
            section, buf = line[3:].strip(), []
        else:
            buf.append(line)
    flush()
    return chunks


class BM25Index:
    def __init__(self, k1: float = 1.4, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.chunks: list[Chunk] = []
        self.df: Counter[str] = Counter()
        self.avgdl = 0.0

    def build(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks
        self.df = Counter()
        for c in chunks:
            self.df.update(set(c.tokens))
        self.avgdl = sum(len(c.tokens) for c in chunks) / max(len(chunks), 1)

    def search(self, q: str, k: int = 4) -> list[tuple[Chunk, float]]:
        terms = tokenize(q)
        n = len(self.chunks)
        scored = []
        for c in self.chunks:
            tf = Counter(c.tokens)
            score = 0.0
            for t in terms:
                if t not in tf:
                    continue
                idf = math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                denom = tf[t] + self.k1 * (1 - self.b + self.b * len(c.tokens) / self.avgdl)
                score += idf * tf[t] * (self.k1 + 1) / denom
            if score > 0:
                scored.append((c, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:k]


_index = BM25Index()
_index_lock = threading.Lock()


def ingest_folder(folder: Path = KNOWLEDGE_DIR) -> int:
    """Load the bundled brand documents into the documents table (idempotent)."""
    added = 0
    for path in sorted(folder.glob("*.md")):
        doc_id = f"doc_{path.stem}"
        if db.one("SELECT id FROM documents WHERE id = ?", (doc_id,)):
            continue
        content = path.read_text(encoding="utf-8")
        title = content.splitlines()[0].lstrip("# ").strip() if content else path.stem
        db.insert("documents", {"id": doc_id, "title": title, "source": f"knowledge/{path.name}",
                                "content": content, "created_at": db.now()})
        added += 1
    return added


def add_document(title: str, content: str, source: str = "upload") -> dict:
    doc_id = db.new_id("doc")
    db.insert("documents", {"id": doc_id, "title": title, "source": source,
                            "content": content, "created_at": db.now()})
    rebuild()
    return {"id": doc_id, "title": title, "chunks": len(chunk_document(doc_id, title, content))}


def delete_document(doc_id: str) -> None:
    db.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    rebuild()


def rebuild() -> int:
    chunks: list[Chunk] = []
    for d in db.query("SELECT id, title, content FROM documents ORDER BY created_at"):
        chunks.extend(chunk_document(d["id"], d["title"], d["content"]))
    with _index_lock:
        _index.build(chunks)
    return len(chunks)


def stats() -> dict:
    return {"chunks": len(_index.chunks), "vocabulary": len(_index.df),
            "documents": len({c.doc_id for c in _index.chunks}), "retriever": "BM25 (local)"}


def search(q: str, k: int = 4) -> list[dict]:
    with _index_lock:
        hits = _index.search(q, k)
    return [{"chunk_id": c.id, "doc_id": c.doc_id, "doc_title": c.doc_title, "section": c.section,
             "text": c.text, "score": round(s, 3), "citation": f"{c.doc_title} › {c.section}"}
            for c, s in hits]


def _extractive_answer(question: str, hits: list[dict]) -> str:
    q_terms = set(tokenize(question))
    sentences = []
    for rank, h in enumerate(hits):
        for sent in re.split(r"(?<=[.!?])\s+", h["text"]):
            overlap = len(q_terms & set(tokenize(sent)))
            if overlap:
                sentences.append((overlap - rank * 0.3, sent.strip(), rank + 1))
    sentences.sort(key=lambda x: x[0], reverse=True)
    picked = sentences[:3]
    if not picked:
        return "I could not find guidance on that in the brand knowledge base."
    return " ".join(f"{s} [{n}]" for _, s, n in picked)


async def answer(question: str, k: int = 4) -> dict:
    hits = search(question, k)
    context = "\n\n".join(f"[{i + 1}] {h['citation']}: {h['text']}" for i, h in enumerate(hits))
    result = await llm.chat_json(
        "You are the brand governance assistant. Answer ONLY from the numbered context. "
        "Cite sources inline as [n]. If the context does not contain the answer, say so. "
        'Return JSON: {"answer": "..."}',
        f"Context:\n{context}\n\nQuestion: {question}",
        temperature=0.1,
    ) if hits else None
    if result and result.get("answer"):
        text, mode = result["answer"], "azure-openai"
    else:
        text, mode = _extractive_answer(question, hits), "local-extractive"
    return {"question": question, "answer": text, "mode": mode, "sources": hits}
