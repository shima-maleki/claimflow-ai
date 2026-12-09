"""Step 4: index policy clauses in Chroma and retrieve the relevant ones."""
import re
from pathlib import Path

import chromadb

from app.schemas.claim import Citation

CLAUSE_RE = re.compile(r"^- \*\*([A-E]-\d+\.\d+)\*\* (.+)$")


def parse_policies(folder: str | Path = "data/policies") -> list[dict]:
    """One chunk per clause, with the product and section kept as metadata."""
    chunks = []
    for path in sorted(Path(folder).glob("policy_*.md")):
        product = path.stem.split("_")[1].upper()
        section = ""
        for line in path.read_text().splitlines():
            if line.startswith("## "):
                section = re.sub(r"^\d+\.\s*", "", line[3:]).strip()
            elif m := CLAUSE_RE.match(line):
                chunks.append({"clause_id": m[1], "text": m[2],
                               "product": product, "section": section})
    return chunks


def build_index(client: chromadb.ClientAPI | None = None,
                folder: str | Path = "data/policies"):
    client = client or chromadb.PersistentClient(path=".chroma")
    col = client.get_or_create_collection("policy_clauses")
    chunks = parse_policies(folder)
    col.upsert(
        ids=[c["clause_id"] for c in chunks],
        # Section name is part of the embedded text: "Exclusions: No cover if ..."
        documents=[f"{c['section']}: {c['text']}" for c in chunks],
        metadatas=[{"product": c["product"], "section": c["section"], "text": c["text"]}
                   for c in chunks],
    )
    return col


def retrieve(col, query: str, product: str, k: int = 5) -> list[Citation]:
    res = col.query(query_texts=[query], n_results=k, where={"product": product})
    return [Citation(clause_id=cid, text=meta["text"], section=meta["section"])
            for cid, meta in zip(res["ids"][0], res["metadatas"][0])]


COVER_SECTION = "What is covered"


def clause_texts() -> dict[str, str]:
    return {c["clause_id"]: c["text"] for c in parse_policies()}


def clause_citations() -> dict[str, Citation]:
    """Every policy clause as a Citation that carries its section (used for citation role checks)."""
    return {c["clause_id"]: Citation(clause_id=c["clause_id"], text=c["text"], section=c["section"])
            for c in parse_policies()}


def clauses_for_claim(col, description: str, product: str, k: int = 3) -> list[Citation]:
    """Top-k coverage clauses by similarity + ALL exclusions/conditions of the product.

    Why: exclusions are never semantically close to an incident description, but an
    assessor must always check every one of them.
    """
    res = col.query(query_texts=[description or "claim"], n_results=k,
                    where={"$and": [{"product": product}, {"section": COVER_SECTION}]})
    picked = dict(zip(res["ids"][0], res["metadatas"][0]))
    rest = col.get(where={"$and": [{"product": product}, {"section": {"$ne": COVER_SECTION}}]})
    picked.update(zip(rest["ids"], rest["metadatas"]))
    return [Citation(clause_id=i, text=m["text"], section=m["section"]) for i, m in sorted(picked.items())]
