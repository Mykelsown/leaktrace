"""HTTP handlers. Parse and validate input, call services, shape JSON. No business logic here."""

import json
import logging
import time

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from web3 import Web3

from . import services
from .chain import ChainError
from .models import ChainEvent, Dataset, LeakReport, License

log = logging.getLogger(__name__)
MAX_UPLOAD = 5 * 1024 * 1024


def _error(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


def handle_errors(view):
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except services.ServiceError as exc:
            return _error(str(exc), exc.status)
        except ChainError as exc:
            return _error(str(exc), 502)
        except Exception:
            log.exception("unhandled error in %s", view.__name__)
            return _error("Something went wrong on the server.", 500)

    wrapped.__name__ = view.__name__
    return wrapped


def _dataset_json(d: Dataset) -> dict:
    f = d.file
    return {
        "dataset_id": d.dataset_id,
        "owner": d.owner,
        "content_hash": d.content_hash,
        "name": f.name if f else None,
        "file_uploaded": f is not None,
        "uri": d.uri,
        "price": str(d.price),
        "license_duration": d.license_duration,
        "active": d.active,
        "licenses": d.licenses.count(),
        "created_tx": d.created_tx,
    }


def _license_json(lic: License) -> dict:
    return {
        "license_id": lic.license_id,
        "dataset_id": lic.dataset.dataset_id,
        "dataset_name": lic.dataset.file.name if lic.dataset.file else None,
        "holder": lic.holder,
        "original_licensee": lic.original_licensee,
        "expires_at": lic.expires_at,
        "expired": lic.expires_at <= time.time(),
        "revoked": lic.revoked,
        "purpose": lic.purpose,
        "price_paid": str(lic.price_paid),
        "downloads": lic.grants.count(),
        "leaks": lic.leaks.count(),
        "created_tx": lic.created_tx,
    }


@require_GET
def config(request):
    return JsonResponse(
        {
            "chain_id": settings.CHAIN_ID,
            "rpc_url": settings.RPC_URL,
            "leaktrace_address": settings.LEAKTRACE_ADDRESS,
            "usdc_address": settings.USDC_ADDRESS,
            "explorer_url": settings.EXPLORER_URL,
        }
    )


@csrf_exempt
@require_POST
@handle_errors
def upload_dataset(request):
    f = request.FILES.get("file")
    if f is None:
        return _error("Attach a CSV file in the 'file' field.")
    if f.size > MAX_UPLOAD:
        return _error("File is larger than 5 MB.")
    content = f.read()
    f.seek(0)
    df = services.store_dataset_file(request.POST.get("name") or f.name, content, f)
    return JsonResponse({"content_hash": df.content_hash, "name": df.name})


@require_GET
@handle_errors
def list_datasets(request):
    services.sync_if_stale()
    return JsonResponse({"datasets": [_dataset_json(d) for d in Dataset.objects.order_by("-dataset_id")]})


@require_GET
@handle_errors
def list_licenses(request):
    services.sync_if_stale()
    qs = License.objects.select_related("dataset").order_by("-license_id")
    holder = request.GET.get("holder")
    if holder:
        if not Web3.is_address(holder):
            return _error("Invalid holder address.")
        qs = qs.filter(holder=Web3.to_checksum_address(holder))
    owner = request.GET.get("dataset_owner")
    if owner:
        if not Web3.is_address(owner):
            return _error("Invalid dataset_owner address.")
        qs = qs.filter(dataset__owner=Web3.to_checksum_address(owner))
    return JsonResponse({"licenses": [_license_json(lic) for lic in qs]})


@require_GET
def download_message(request, license_id: int):
    address = request.GET.get("address", "")
    if not Web3.is_address(address):
        return _error("Invalid wallet address.")
    ts = int(time.time())
    return JsonResponse({"message": services.download_message(license_id, address, ts), "timestamp": ts})


@csrf_exempt
@require_POST
@handle_errors
def download(request, license_id: int):
    try:
        body = json.loads(request.body)
        address, signature, timestamp = str(body["address"]), str(body["signature"]), int(body["timestamp"])
    except (ValueError, KeyError, TypeError):
        return _error("Send JSON with address, signature and timestamp.")
    result = services.download(license_id, address, timestamp, signature)
    resp = HttpResponse(result.content, content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{result.filename}"'
    resp["X-File-Hash"] = result.file_hash
    resp["X-Access-Tx"] = result.tx_hash
    resp["Access-Control-Expose-Headers"] = "X-File-Hash, X-Access-Tx, Content-Disposition"
    return resp


@csrf_exempt
@require_POST
@handle_errors
def detect_leak(request):
    f = request.FILES.get("file")
    if f is None:
        return _error("Attach the suspected leaked file in the 'file' field.")
    if f.size > MAX_UPLOAD:
        return _error("File is larger than 5 MB.")
    r = services.detect_leak(f.read())
    return JsonResponse(r.__dict__)


@require_GET
def list_leaks(request):
    leaks = LeakReport.objects.select_related("license__dataset").order_by("-created_at")
    return JsonResponse(
        {
            "leaks": [
                {
                    "license_id": lk.license.license_id,
                    "dataset_id": lk.license.dataset.dataset_id,
                    "accessor": lk.accessor,
                    "evidence_hash": lk.evidence_hash,
                    "matched_tokens": lk.matched_tokens,
                    "tx_hash": lk.tx_hash,
                    "created_at": lk.created_at.isoformat(),
                }
                for lk in leaks
            ]
        }
    )


@require_GET
@handle_errors
def activity(request):
    services.sync_if_stale()
    events = ChainEvent.objects.all()[:50]
    return JsonResponse(
        {
            "events": [
                {"name": e.name, "args": e.args, "tx_hash": e.tx_hash, "block_number": e.block_number}
                for e in events
            ]
        }
    )


@require_GET
@handle_errors
def reconcile(request):
    return JsonResponse(services.reconcile())
