import chromadb

from app.rag.policy_index import build_index, parse_policies, retrieve
from tests.test_data import policy_clause_ids


def test_parser_finds_every_clause_once():
    chunks = parse_policies()
    ids = [c["clause_id"] for c in chunks]
    assert len(ids) == len(set(ids)) and set(ids) == policy_clause_ids()


def test_retrieval_is_restricted_to_the_claim_product_and_finds_obvious_clause():
    col = build_index(chromadb.EphemeralClient())
    hits = retrieve(col, "Hailstorm dented the bonnet while parked", "A", k=3)
    assert all(h.clause_id.startswith("A-") for h in hits)
    assert hits[0].clause_id == "A-1.4"
