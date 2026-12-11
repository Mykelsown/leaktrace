import time

import pytest
from django.test import override_settings
from eth_account import Account
from eth_account.messages import encode_defunct

from core import fingerprint, services
from core.models import AccessGrant, ChainEvent, Dataset, DatasetFile, LeakReport, License

CSV = (
    b"customer_id,name,email,balance\n1,Ada,ada@corp.io,100\n2,Bayo,bayo@corp.io,250\n3,Chi,chi@corp.io,75\n"
)
SECRET = "test-secret"


class FakeChain:
    """Stands in for ChainClient. Records every operator transaction."""

    def __init__(self):
        self.states = {}
        self.sent = []
        self.next_id = 1

    def license_state(self, license_id):
        return self.states.get(license_id, {"exists": False})

    def log_access(self, license_id, accessor, file_hash):
        self.sent.append(("logAccess", license_id, accessor, file_hash))
        return f"0xaccess{len(self.sent)}"

    def report_leak(self, license_id, accessor, evidence_hash):
        self.sent.append(("reportLeak", license_id, accessor, evidence_hash))
        return f"0xleak{len(self.sent)}"

    def next_license_id(self):
        return self.next_id

    def latest_block(self):
        return -1

    def get_logs(self, a, b):
        return []


def _event(name, args, tx="0xtx1", idx=0, block=1):
    return {"name": name, "args": args, "tx_hash": tx, "log_index": idx, "block_number": block}


def _seed(holder):
    """Dataset + license as the indexer would build them, plus the uploaded file."""
    content_hash = services.keccak_hex(CSV)
    DatasetFile.objects.create(content_hash=content_hash, name="customers.csv", content=CSV)
    ds = Dataset.objects.create(
        dataset_id=1,
        owner="0xOwner",
        content_hash=content_hash,
        price=0,
        license_duration=100,
        created_tx="0x",
    )
    return License.objects.create(
        license_id=1,
        dataset=ds,
        holder=holder,
        original_licensee=holder,
        expires_at=int(time.time()) + 100,
        created_tx="0x",
    )


# ------------------------------------------------------------------ fingerprint


def test_fingerprint_is_deterministic_and_unique_per_token():
    a1 = fingerprint.fingerprint_csv(CSV, "aaaa1111", 3)
    a2 = fingerprint.fingerprint_csv(CSV, "aaaa1111", 3)
    b = fingerprint.fingerprint_csv(CSV, "bbbb2222", 3)
    assert a1 == a2
    assert a1 != b
    assert len(a1.decode().strip().splitlines()) == 1 + 3 + 3  # header + real + canaries


def test_fingerprint_keeps_all_real_rows():
    out = fingerprint.fingerprint_csv(CSV, "aaaa1111", 3).decode()
    for line in CSV.decode().strip().splitlines():
        assert line in out


def test_find_tokens_survives_reordering_and_subset():
    out = fingerprint.fingerprint_csv(CSV, "aaaa1111", 3).decode().splitlines()
    leaked = "\n".join(reversed(out[2:])).encode()  # header dropped, rows shuffled
    assert "aaaa1111" in fingerprint.find_tokens(leaked, ["aaaa1111", "bbbb2222"])
    assert fingerprint.find_tokens(CSV, ["aaaa1111"]) == {}


def test_canary_token_depends_on_license_and_accessor():
    t = fingerprint.canary_token(SECRET, 1, "0xAbC")
    assert t == fingerprint.canary_token(SECRET, 1, "0xabc")  # case-insensitive address
    assert t != fingerprint.canary_token(SECRET, 2, "0xabc")
    assert t != fingerprint.canary_token(SECRET, 1, "0xdef")


# ------------------------------------------------------------------ indexer


@pytest.mark.django_db
def test_indexer_processing_same_log_twice_is_a_noop():
    ev = _event(
        "DatasetRegistered",
        {"datasetId": 1, "owner": "0xO", "contentHash": "0xh", "uri": "", "price": 5, "licenseDuration": 9},
    )
    assert services.apply_event(ev) is True
    assert services.apply_event(ev) is False
    assert ChainEvent.objects.count() == 1
    assert Dataset.objects.count() == 1


@pytest.mark.django_db
def test_indexer_tracks_transfer_and_revoke():
    services.apply_event(
        _event(
            "DatasetRegistered",
            {
                "datasetId": 1,
                "owner": "0xO",
                "contentHash": "0xh",
                "uri": "",
                "price": 5,
                "licenseDuration": 9,
            },
            idx=0,
        )
    )
    zero = services.ZERO
    services.apply_event(_event("Transfer", {"from": zero, "to": "0xA", "tokenId": 1}, idx=1))
    services.apply_event(
        _event(
            "LicenseIssued",
            {
                "licenseId": 1,
                "datasetId": 1,
                "licensee": "0xA",
                "expiresAt": 99,
                "purpose": "p",
                "pricePaid": 5,
            },
            idx=2,
        )
    )
    services.apply_event(_event("Transfer", {"from": "0xA", "to": "0xB", "tokenId": 1}, tx="0xtx2"))
    services.apply_event(_event("LicenseRevoked", {"licenseId": 1, "datasetId": 1}, tx="0xtx3"))
    lic = License.objects.get(license_id=1)
    assert lic.holder == "0xB"
    assert lic.original_licensee == "0xA"
    assert lic.revoked is True


# ------------------------------------------------------------------ gateway


def _signed(acct, license_id=1, ts=None):
    ts = ts or int(time.time())
    msg = services.download_message(license_id, acct.address, ts)
    return ts, acct.sign_message(encode_defunct(text=msg)).signature.hex()


@pytest.mark.django_db
@override_settings(FINGERPRINT_SECRET=SECRET, MEDIA_ROOT="/tmp/leaktrace-test-media")
def test_download_logs_access_once_and_reuses_grant():
    acct = Account.create()
    _seed(acct.address)
    chain = FakeChain()
    chain.states[1] = {"exists": True, "owner": acct.address, "valid": True, "revoked": False}

    ts, sig = _signed(acct)
    first = services.download(1, acct.address, ts, sig, client=chain)
    second = services.download(1, acct.address, ts, sig, client=chain)

    assert first.content == second.content
    assert [s[0] for s in chain.sent] == ["logAccess"]  # no duplicate onchain log
    assert AccessGrant.objects.count() == 1


@pytest.mark.django_db
@override_settings(FINGERPRINT_SECRET=SECRET, MEDIA_ROOT="/tmp/leaktrace-test-media")
def test_download_rejects_wrong_signer_non_holder_and_invalid():
    holder, other = Account.create(), Account.create()
    _seed(holder.address)
    chain = FakeChain()
    chain.states[1] = {"exists": True, "owner": holder.address, "valid": True, "revoked": False}

    ts, sig = _signed(other)
    with pytest.raises(services.ServiceError) as e:
        services.download(1, holder.address, ts, sig, client=chain)  # signed by someone else
    assert e.value.status == 401

    with pytest.raises(services.ServiceError) as e:
        services.download(1, other.address, ts, sig, client=chain)  # valid sig, not the holder
    assert e.value.status == 403

    chain.states[1]["valid"] = False
    ts, sig = _signed(holder)
    with pytest.raises(services.ServiceError) as e:
        services.download(1, holder.address, ts, sig, client=chain)
    assert e.value.status == 403

    old_ts, old_sig = _signed(holder, ts=int(time.time()) - 3600)
    with pytest.raises(services.ServiceError) as e:
        services.download(1, holder.address, old_ts, old_sig, client=chain)
    assert e.value.status == 401
    assert chain.sent == []


# ------------------------------------------------------------------ leak detection


@pytest.mark.django_db
@override_settings(FINGERPRINT_SECRET=SECRET, MEDIA_ROOT="/tmp/leaktrace-test-media")
def test_detect_leak_names_downloader_and_reports_once():
    acct = Account.create()
    _seed(acct.address)
    chain = FakeChain()
    chain.states[1] = {"exists": True, "owner": acct.address, "valid": True, "revoked": False}
    ts, sig = _signed(acct)
    leaked = services.download(1, acct.address, ts, sig, client=chain).content

    r1 = services.detect_leak(leaked, client=chain)
    r2 = services.detect_leak(leaked, client=chain)

    assert r1.found and r1.license_id == 1 and r1.accessor == acct.address
    assert r2.already_reported and r2.tx_hash == r1.tx_hash
    assert [s[0] for s in chain.sent] == ["logAccess", "reportLeak"]
    assert LeakReport.objects.count() == 1


@pytest.mark.django_db
def test_detect_leak_clean_file_reports_nothing():
    chain = FakeChain()
    r = services.detect_leak(CSV, client=chain)
    assert r.found is False
    assert chain.sent == []


# ------------------------------------------------------------------ reconcile


@pytest.mark.django_db
@override_settings(MEDIA_ROOT="/tmp/leaktrace-test-media")
def test_reconcile_flags_holder_mismatch_and_missing_license():
    _seed("0xA")
    chain = FakeChain()
    chain.states[1] = {"exists": True, "owner": "0xB", "valid": True, "revoked": False}
    chain.next_id = 3  # chain has licenses 1 and 2, DB only has 1
    r = services.reconcile(client=chain)
    fields = {(i["license_id"], i["field"]) for i in r["issues"]}
    assert fields == {(1, "holder"), (2, "missing_in_db")}
    assert r["in_sync"] is False


def test_canary_rows_do_not_duplicate_ids_and_email_matches_name():
    out = fingerprint.fingerprint_csv(CSV, "aaaa1111", 3).decode().strip().splitlines()[1:]
    ids = [line.split(",")[0] for line in out]
    assert len(ids) == len(set(ids))
    canaries = [line.split(",") for line in out if "aaaa1111" in line]
    assert len(canaries) == 3
    for _, name, email, _ in canaries:
        assert email == name.lower().replace(" ", ".") + ".aaaa1111@example.com"


def test_canary_rows_copy_real_values_in_non_key_columns():
    real = [line.split(",") for line in CSV.decode().strip().splitlines()[1:]]
    out = fingerprint.fingerprint_csv(CSV, "aaaa1111", 3).decode().strip().splitlines()[1:]
    for row in (line.split(",") for line in out if "aaaa1111" in line):
        assert row[3] in {r[3] for r in real}  # balance copied, not invented


@pytest.mark.django_db
def test_indexer_rebuilds_leak_reports_from_chain_once():
    _seed("0xHolder")
    ev = _event(
        "LeakReported",
        {"licenseId": 1, "accessor": "0xHolder", "evidenceHash": "0xe", "reporter": "0xOp"},
        tx="0xleak",
    )
    services.apply_event(ev)
    services.apply_event(ev)
    report = LeakReport.objects.get()
    assert report.accessor == "0xHolder" and report.tx_hash == "0xleak"
