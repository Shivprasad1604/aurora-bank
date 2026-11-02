from payments_core.domain.audit.chain import GENESIS, compute_hash, verify_chain


def _chain(n: int) -> list[dict]:
    rows, prev = [], GENESIS
    for i in range(1, n + 1):
        row = {
            "seq": i,
            "id": f"id{i}",
            "occurred_at": "2026-01-01T00:00:00+00:00",
            "actor_type": "SYSTEM",
            "action": "X",
            "entity_type": "T",
            "after": {"v": i},
            "prev_hash": prev,
        }
        row["hash"] = compute_hash(prev, row)
        rows.append(row)
        prev = row["hash"]
    return rows


def test_valid_chain() -> None:
    v = verify_chain(_chain(10))
    assert v.valid and v.checked == 10


def test_edit_detected() -> None:
    rows = _chain(10)
    rows[4]["after"] = {"v": 999}
    v = verify_chain(rows)
    assert not v.valid and v.first_broken_seq == 5


def test_deletion_detected() -> None:
    rows = _chain(10)
    del rows[3]
    assert verify_chain(rows).first_broken_seq == 5


def test_hash_is_canonical() -> None:
    a = {"seq": 1, "action": "X", "after": {"b": 1, "a": 2}}
    b = {"after": {"a": 2, "b": 1}, "action": "X", "seq": 1}
    assert compute_hash(GENESIS, a) == compute_hash(GENESIS, b)
