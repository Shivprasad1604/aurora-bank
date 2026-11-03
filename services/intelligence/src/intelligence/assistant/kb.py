"""Knowledge base (SPEC 17): markdown docs in data/kb → 400–600-token chunks → 384-d embeddings
in `assistant.kb_chunks` (pgvector) → cosine top-4 with score ≥ 0.35.

Embedders: `MiniLMEmbedder` (all-MiniLM-L6-v2 via fastembed/ONNX, 384-d, the production
default) and `HashingEmbedder` (deterministic bag-of-words hashing, 384-d; tests and offline CI).
"""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from pbip_common.ids import uuid7
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

DIM = 384
TOP_K = 4
MIN_SCORE = 0.35
TARGET_TOKENS = (400, 600)


class Embedder(Protocol):
    name: str
    min_score: float

    def embed(self, texts: list[str]) -> list[list[float]]: ...


_WORD = re.compile(r"[a-z0-9₹]+")
_STOP_WORDS = (
    "a an and are as at be by can do does for from has have how i if in is it its my "
    "of on or our so that the this to was what when where which who why will with you "
    "your me we"
)
_STOP = frozenset(_WORD.findall(_STOP_WORDS))


def _stem(w: str) -> str:
    for suf in ("ing", "ies", "ied", "es", "ed", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w


class HashingEmbedder:
    name = "hashing-v1"
    # Sparse bag-of-words vectors score lower than sentence embeddings for the same
    # match, so this stand-in has its own threshold (tests/offline only).
    min_score = 0.12

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            words = [_stem(w) for w in _WORD.findall(t.lower()) if w not in _STOP]
            feats = words + [f"{a}_{b}" for a, b in itertools.pairwise(words)]
            v = [0.0] * DIM
            for f in feats:
                h = hashlib.blake2b(f.encode(), digest_size=8).digest()
                idx = int.from_bytes(h[:4], "little") % DIM
                v[idx] += 1.0 if h[4] & 1 else -1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


class MiniLMEmbedder:
    name = "minilm-l6-v2"
    min_score = MIN_SCORE

    def __init__(self, cache_dir: str | None = None) -> None:
        self._cache_dir = cache_dir
        self._model: Any = None  # loaded on first use: service start never waits on a download

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(
                "sentence-transformers/all-MiniLM-L6-v2", cache_dir=self._cache_dir
            )
        return [[float(x) for x in v] for v in self._model.embed(texts)]


def build_embedder(kind: str, cache_dir: str | None = None) -> Embedder:
    return MiniLMEmbedder(cache_dir) if kind == "minilm" else HashingEmbedder()


@dataclass(frozen=True)
class Doc:
    slug: str
    title: str
    body: str


@dataclass(frozen=True)
class Chunk:
    slug: str
    title: str
    index: int
    content: str


def load_docs(folder: Path) -> list[Doc]:
    docs = []
    for path in sorted(folder.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        first = raw.splitlines()[0] if raw else path.stem
        docs.append(Doc(path.stem, first.lstrip("# ").strip(), raw))
    return docs


def _tokens(s: str) -> int:
    return max(1, round(len(s.split()) * 1.33))  # ≈ tokens for English prose


def chunk(doc: Doc) -> list[Chunk]:
    """Split on paragraphs into ~400–600-token chunks; short docs are a single chunk. Each chunk
    starts with the doc title so it stays meaningful on its own."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", doc.body) if p.strip()]
    chunks: list[list[str]] = [[]]
    for p in paras:
        cur = chunks[-1]
        if cur and _tokens("\n\n".join([*cur, p])) > TARGET_TOKENS[1]:
            chunks.append([p])
        else:
            cur.append(p)
    out = []
    for i, parts in enumerate(c for c in chunks if c):
        body = "\n\n".join(parts)
        if i > 0:
            body = f"# {doc.title}\n\n{body}"
        out.append(Chunk(doc.slug, doc.title, i, body))
    return out


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


class KnowledgeBase:
    def __init__(self, sm: async_sessionmaker[AsyncSession], embedder: Embedder) -> None:
        self._sm = sm
        self._emb = embedder
        self._min = embedder.min_score

    async def reindex(self, docs: list[Doc]) -> dict[str, int]:
        chunks = [c for d in docs for c in chunk(d)]
        vectors = self._emb.embed([c.content for c in chunks])
        async with self._sm() as s, s.begin():
            await s.execute(text("DELETE FROM assistant.kb_chunks"))
            for c, v in zip(chunks, vectors, strict=True):
                await s.execute(
                    text(
                        "INSERT INTO assistant.kb_chunks VALUES (:i, :s, :t, :n, :c, "
                        "CAST(:e AS vector), :m)"
                    ),
                    {
                        "i": uuid7(),
                        "s": c.slug,
                        "t": c.title,
                        "n": c.index,
                        "c": c.content,
                        "e": _vec(v),
                        "m": self._emb.name,
                    },
                )
        return {"docs": len(docs), "chunks": len(chunks)}

    async def search(self, query: str, k: int = TOP_K) -> list[dict[str, Any]]:
        q = _vec(self._emb.embed([query])[0])
        async with self._sm() as s:
            rows = (
                await s.execute(
                    text(
                        "SELECT doc_slug, title, chunk_index, content, "
                        "1 - (embedding <=> CAST(:q AS vector)) AS score FROM assistant.kb_chunks "
                        "ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"
                    ),
                    {"q": q, "k": k},
                )
            ).all()
        return [
            {
                "doc_slug": r[0],
                "title": r[1],
                "chunk": r[2],
                "content": r[3],
                "score": round(float(r[4]), 3),
            }
            for r in rows
            if float(r[4]) >= self._min
        ]
