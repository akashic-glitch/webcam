from leader.ledger import Ledger


REQUIRED = {"html_fields", "address"}


def test_upsert_and_is_done(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")

    assert ledger.is_done("REF-1", REQUIRED) is False

    ledger.upsert_field_group("REF-1", "html_fields", "done", {"FirstName": "Jane"})
    assert ledger.is_done("REF-1", REQUIRED) is False  # only one of the required groups done

    ledger.upsert_field_group("REF-1", "address", "done", {"City": "PLUMPTON"})
    assert ledger.is_done("REF-1", REQUIRED) is True

    assert ledger.get_lead_data("REF-1") == {"FirstName": "Jane", "City": "PLUMPTON"}


def test_repeated_upsert_is_idempotent_not_duplicated(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")

    ledger.upsert_field_group("REF-1", "html_fields", "done")
    ledger.upsert_field_group("REF-1", "html_fields", "done")

    with ledger._cursor() as cur:
        cur.execute("SELECT COUNT(*) as c FROM referrals WHERE referral_id = ?", ("REF-1",))
        count = cur.fetchone()["c"]
    assert count == 1


def test_get_pending_filters_done_referrals(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")

    ledger.upsert_field_group("REF-1", "only_group", "done")
    ledger.upsert_field_group("REF-2", "only_group", "pending")

    assert ledger.get_pending(["REF-1", "REF-2", "REF-3"], {"only_group"}) == ["REF-2", "REF-3"]


def test_partial_failure_preserved_per_field_group(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")

    ledger.upsert_field_group("REF-1", "html_fields", "done")
    ledger.upsert_field_group("REF-1", "address", "failed: Client Details heading not found")

    status = ledger.get_field_group_status("REF-1")
    assert status["html_fields"] == "done"
    assert status["address"].startswith("failed:")
    assert ledger.is_done("REF-1", {"html_fields", "address"}) is False


def test_summarize_run(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")

    ledger.upsert_field_group("REF-DONE", "only_group", "done")
    ledger.upsert_field_group("REF-FAILED", "address", "failed: boom")
    ledger.upsert_field_group("REF-PENDING", "only_group", "pending")

    summary = ledger.summarize_run()
    assert summary["total"] == 3
    assert summary["done"] == 1
    assert summary["pending"] == 1
    assert summary["failed"] == {"REF-FAILED": ["address"]}


def test_persists_across_reopen(tmp_path):
    path = tmp_path / "ledger.db"
    ledger = Ledger(path)
    ledger.upsert_field_group("REF-1", "only_group", "done")
    ledger.close()

    reopened = Ledger(path)
    assert reopened.is_done("REF-1", {"only_group"}) is True
