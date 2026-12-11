"""Business logic. Views call these; these call models and the chain client."""

import logging
import time
from dataclasses import dataclass

from django.conf import settings
from django.db import IntegrityError, transaction
from web3 import Web3

from . import fingerprint
from .chain import ChainClient, ChainError, get_client, keccak_hex, recover_signer
from .models import AccessGrant, ChainEvent, Dataset, DatasetFile, IndexerState, LeakReport, License

log = logging.getLogger(__name__)
ZERO = "0x0000000000000000000000000000000000000000"
INDEXER_KEY = "leaktrace"
BLOCK_CHUNK = 2000


class ServiceError(Exception):
    """Expected, user-facing failure. `status` maps to the HTTP code."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ datasets


def store_dataset_file(name: str, content: bytes) -> DatasetFile:
    if not content:
        raise ServiceError("The file is empty.")
    try:
        fingerprint.fingerprint_csv(content, "00000000", 1)  # validates CSV shape
    except (ValueError, UnicodeDecodeError) as exc:
        raise ServiceError(f"Not a usable CSV: {exc}") from exc
    content_hash = keccak_hex(content)
    existing = DatasetFile.objects.filter(content_hash=content_hash).first()
    if existing:
        return existing
    return DatasetFile.objects.create(content_hash=content_hash, name=name[:200], content=content)


# ------------------------------------------------------------------ indexer


def apply_event(ev: dict) -> bool:
    """Store one decoded log and project it. Returns False if it was already processed.

    Idempotent: the (tx_hash, log_index) unique constraint means a worker that sees
    the same log twice (restart, overlapping ranges) changes nothing the second time.
    """
    with transaction.atomic():
        _, created = ChainEvent.objects.get_or_create(
            tx_hash=ev["tx_hash"],
            log_index=ev["log_index"],
            defaults={"block_number": ev["block_number"], "name": ev["name"], "args": ev["args"]},
        )
        if not created:
            return False
        _project(ev["name"], ev["args"], ev["tx_hash"])
    return True


def _project(name: str, a: dict, tx_hash: str) -> None:
    if name == "DatasetRegistered":
        Dataset.objects.update_or_create(
            dataset_id=int(a["datasetId"]),
            defaults={
                "owner": a["owner"],
                "content_hash": a["contentHash"],
                "uri": a["uri"],
                "price": int(a["price"]),
                "license_duration": int(a["licenseDuration"]),
                "created_tx": tx_hash,
            },
        )
    elif name == "DatasetActiveSet":
        Dataset.objects.filter(dataset_id=int(a["datasetId"])).update(active=a["active"])
    elif name == "LicenseIssued":
        License.objects.update_or_create(
            license_id=int(a["licenseId"]),
            defaults={
                "dataset": Dataset.objects.get(dataset_id=int(a["datasetId"])),
                "holder": a["licensee"],
                "original_licensee": a["licensee"],
                "expires_at": int(a["expiresAt"]),
                "purpose": a["purpose"],
                "price_paid": int(a["pricePaid"]),
                "created_tx": tx_hash,
            },
        )
    elif name == "Transfer" and a["from"] != ZERO and a["to"] != ZERO:
        License.objects.filter(license_id=int(a["tokenId"])).update(holder=a["to"])
    elif name == "LicenseRevoked":
        License.objects.filter(license_id=int(a["licenseId"])).update(revoked=True)
    elif name == "LeakReported":
        # The chain is the source of truth, so a fresh database rebuilds leak records too.
        lic = License.objects.filter(license_id=int(a["licenseId"])).first()
        if lic:
            LeakReport.objects.get_or_create(
                tx_hash=tx_hash,
                defaults={
                    "license": lic,
                    "accessor": a["accessor"],
                    "evidence_hash": a["evidenceHash"],
                    "matched_tokens": 0,
                },
            )


_last_sync = 0.0


def sync_if_stale(client: ChainClient | None = None) -> int:
    """Sync from request handlers at most once per SYNC_MIN_INTERVAL seconds.

    Many open browser tabs poll the API; without this each poll would hit the RPC.
    """
    global _last_sync
    if time.monotonic() - _last_sync < settings.SYNC_MIN_INTERVAL:
        return 0
    _last_sync = time.monotonic()
    try:
        return sync_once(client)
    except Exception:
        log.warning("background sync failed; serving indexed data", exc_info=True)
        return 0


def sync_once(client: ChainClient | None = None) -> int:
    """Index new blocks up to the chain head. Returns the number of new events."""
    client = client or get_client()
    state, _ = IndexerState.objects.get_or_create(
        key=INDEXER_KEY, defaults={"last_block": settings.INDEXER_START_BLOCK - 1}
    )
    head = client.latest_block()
    new = 0
    start = state.last_block + 1
    while start <= head:
        end = min(head, start + BLOCK_CHUNK - 1)
        for ev in client.get_logs(start, end):
            new += apply_event(ev)
        state.last_block = end
        state.save(update_fields=["last_block"])
        start = end + 1
    return new


# ------------------------------------------------------------------ gateway


def download_message(license_id: int, address: str, timestamp: int) -> str:
    return (
        "LeakTrace download request\n"
        f"License: {license_id}\n"
        f"Account: {Web3.to_checksum_address(address)}\n"
        f"Timestamp: {timestamp}"
    )


@dataclass
class Download:
    filename: str
    content: bytes
    file_hash: str
    tx_hash: str


def download(license_id: int, address: str, timestamp: int, signature: str, client=None) -> Download:
    client = client or get_client()
    if not Web3.is_address(address):
        raise ServiceError("Invalid wallet address.")
    address = Web3.to_checksum_address(address)
    if abs(time.time() - timestamp) > settings.DOWNLOAD_SIGNATURE_MAX_AGE:
        raise ServiceError("Signature expired. Sign the request again.", 401)
    try:
        signer = recover_signer(download_message(license_id, address, timestamp), signature)
    except Exception as exc:
        raise ServiceError("Signature could not be verified.", 401) from exc
    if signer != address:
        raise ServiceError("Signature does not match the wallet.", 401)

    # Permission comes from the chain, not the DB.
    state = client.license_state(license_id)
    if not state["exists"]:
        raise ServiceError("License not found onchain.", 404)
    if state["owner"] != address:
        raise ServiceError("This wallet does not hold the license.", 403)
    if not state["valid"]:
        raise ServiceError("License is expired or revoked.", 403)

    lic = License.objects.filter(license_id=license_id).select_related("dataset").first()
    if lic is None:
        sync_once(client)  # indexer may lag a block behind a fresh purchase
        lic = License.objects.filter(license_id=license_id).select_related("dataset").first()
    if lic is None:
        raise ServiceError("License is not indexed yet. Try again in a few seconds.", 409)
    df = lic.dataset.file
    if df is None:
        raise ServiceError("The data owner has not uploaded the file for this dataset.", 404)

    token = fingerprint.canary_token(settings.FINGERPRINT_SECRET, license_id, address)
    content = fingerprint.fingerprint_csv(bytes(df.content), token, settings.CANARY_ROWS)
    file_hash = keccak_hex(content)
    filename = f"{df.name.rsplit('.', 1)[0]}-license-{license_id}.csv"

    existing = AccessGrant.objects.filter(license=lic, accessor=address).first()
    if existing and existing.file_hash == file_hash:
        return Download(filename, content, file_hash, existing.tx_hash)

    try:
        tx_hash = client.log_access(license_id, address, file_hash)
    except ChainError as exc:
        raise ServiceError(str(exc), 502) from exc
    try:
        AccessGrant.objects.update_or_create(
            license=lic,
            accessor=address,
            defaults={"canary_token": token, "file_hash": file_hash, "tx_hash": tx_hash},
        )
    except IntegrityError:
        pass  # a parallel request for the same grant won the race; same token, same file
    return Download(filename, content, file_hash, tx_hash)


# ------------------------------------------------------------------ leak detection


@dataclass
class LeakResult:
    found: bool
    license_id: int | None = None
    accessor: str | None = None
    matched_tokens: int = 0
    evidence_hash: str | None = None
    tx_hash: str | None = None
    already_reported: bool = False


def detect_leak(content: bytes, client=None) -> LeakResult:
    if not content:
        raise ServiceError("The file is empty.")
    grants = list(AccessGrant.objects.select_related("license"))
    hits = fingerprint.find_tokens(content, [g.canary_token for g in grants])
    evidence_hash = keccak_hex(content)
    if not hits:
        return LeakResult(found=False, evidence_hash=evidence_hash)

    token = max(hits, key=hits.get)
    grant = next(g for g in grants if g.canary_token == token)
    prior = LeakReport.objects.filter(license=grant.license, evidence_hash=evidence_hash).first()
    if prior:
        return LeakResult(
            True, grant.license.license_id, grant.accessor, hits[token], evidence_hash, prior.tx_hash, True
        )

    client = client or get_client()
    try:
        tx_hash = client.report_leak(grant.license.license_id, grant.accessor, evidence_hash)
    except ChainError as exc:
        raise ServiceError(str(exc), 502) from exc
    # The indexer may already have stored this report from the chain event; keep one row.
    LeakReport.objects.update_or_create(
        tx_hash=tx_hash,
        defaults={
            "license": grant.license,
            "accessor": grant.accessor,
            "evidence_hash": evidence_hash,
            "matched_tokens": hits[token],
        },
    )
    return LeakResult(True, grant.license.license_id, grant.accessor, hits[token], evidence_hash, tx_hash)


# ------------------------------------------------------------------ reconcile


def reconcile(client=None) -> dict:
    """Compare indexed licenses with live chain state and list every mismatch."""
    client = client or get_client()
    issues = []
    db_ids = set()
    for lic in License.objects.all():
        db_ids.add(lic.license_id)
        s = client.license_state(lic.license_id)
        if not s["exists"]:
            issues.append({"license_id": lic.license_id, "field": "exists", "db": True, "chain": False})
            continue
        if s["owner"] != lic.holder:
            issues.append(
                {"license_id": lic.license_id, "field": "holder", "db": lic.holder, "chain": s["owner"]}
            )
        if s["revoked"] != lic.revoked:
            issues.append(
                {"license_id": lic.license_id, "field": "revoked", "db": lic.revoked, "chain": s["revoked"]}
            )
    chain_count = client.next_license_id() - 1
    for missing in sorted(set(range(1, chain_count + 1)) - db_ids):
        issues.append({"license_id": missing, "field": "missing_in_db", "db": None, "chain": True})
    return {
        "chain_licenses": chain_count,
        "db_licenses": len(db_ids),
        "issues": issues,
        "in_sync": not issues,
    }
