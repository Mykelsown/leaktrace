"""The one place that talks to the blockchain. Everything else goes through ChainClient."""

import json
import logging
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from eth_account import Account
from eth_account.messages import encode_defunct
from web3 import Web3

log = logging.getLogger(__name__)

ABI = json.loads((Path(__file__).parent / "abi" / "LeakTrace.json").read_text())

# Events the indexer projects into the DB, in the order they matter.
INDEXED_EVENTS = [
    "DatasetRegistered",
    "DatasetActiveSet",
    "LicenseIssued",
    "Transfer",
    "LicenseRevoked",
    "TransferApproved",
    "AccessLogged",
    "LeakReported",
]


class ChainError(Exception):
    """A chain call failed. Message is safe to show; details are logged."""


def keccak_hex(data: bytes) -> str:
    return "0x" + Web3.keccak(data).hex().removeprefix("0x")


def recover_signer(message: str, signature: str) -> str:
    return Account.recover_message(encode_defunct(text=message), signature=signature)


class ChainClient:
    def __init__(self, rpc_url: str, address: str, operator_key: str, chain_id: int):
        self.w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 20}))
        self.contract = self.w3.eth.contract(address=Web3.to_checksum_address(address), abi=ABI)
        self.operator = Account.from_key(operator_key) if operator_key else None
        self.chain_id = chain_id

    # ---- reads (the chain is the source of truth for permissions)

    def license_state(self, license_id: int) -> dict:
        c = self.contract.functions
        try:
            owner = c.ownerOf(license_id).call()
        except Exception:
            return {"exists": False}
        dataset_id, expires_at, revoked, purpose = c.licenses(license_id).call()
        return {
            "exists": True,
            "owner": owner,
            "dataset_id": dataset_id,
            "expires_at": expires_at,
            "revoked": revoked,
            "valid": c.isValid(license_id).call(),
        }

    def next_license_id(self) -> int:
        return self.contract.functions.nextLicenseId().call()

    def latest_block(self) -> int:
        return self.w3.eth.block_number

    def get_logs(self, from_block: int, to_block: int) -> list[dict]:
        """All LeakTrace events in a block range, decoded and sorted by chain order.

        One eth_getLogs call per range (filtered by contract address), decoded locally
        by topic. Public RPCs rate-limit hard, so never one request per event type.
        """
        raw = self.w3.eth.get_logs(
            {"address": self.contract.address, "fromBlock": from_block, "toBlock": to_block}
        )
        out = []
        for log_entry in raw:
            if not log_entry["topics"]:
                continue
            event = self._events_by_topic.get(_hex(log_entry["topics"][0]))
            if event is None:
                continue
            entry = event.process_log(log_entry)
            out.append(
                {
                    "name": entry["event"],
                    "tx_hash": _hex(entry["transactionHash"]),
                    "log_index": entry["logIndex"],
                    "block_number": entry["blockNumber"],
                    "args": {k: _jsonable(v) for k, v in entry["args"].items()},
                }
            )
        out.sort(key=lambda e: (e["block_number"], e["log_index"]))
        return out

    @property
    def _events_by_topic(self) -> dict:
        if not hasattr(self, "_topic_map"):
            self._topic_map = {}
            for name in INDEXED_EVENTS:
                event = getattr(self.contract.events, name)()
                self._topic_map[_hex(event.topic)] = event
        return self._topic_map

    # ---- operator writes

    def log_access(self, license_id: int, accessor: str, file_hash: str) -> str:
        return self._send(
            self.contract.functions.logAccess(license_id, Web3.to_checksum_address(accessor), file_hash)
        )

    def report_leak(self, license_id: int, accessor: str, evidence_hash: str) -> str:
        return self._send(
            self.contract.functions.reportLeak(license_id, Web3.to_checksum_address(accessor), evidence_hash)
        )

    def _send(self, fn) -> str:
        if not self.operator:
            raise ChainError("Operator key is not configured on the server.")
        try:
            tx = fn.build_transaction(
                {
                    "from": self.operator.address,
                    "nonce": self.w3.eth.get_transaction_count(self.operator.address, "pending"),
                    "chainId": self.chain_id,
                }
            )
            signed = self.operator.sign_transaction(tx)
            tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
            receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=60)
        except Exception as exc:
            log.exception("operator tx failed")
            raise ChainError("The blockchain transaction failed. Check the server log.") from exc
        if receipt["status"] != 1:
            raise ChainError("The blockchain transaction reverted.")
        return "0x" + tx_hash.hex().removeprefix("0x")


def _hex(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    s = value.hex() if hasattr(value, "hex") and not isinstance(value, str) else str(value)
    return "0x" + s.removeprefix("0x").lower()


def _jsonable(value):
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value) if abs(value) > 2**53 else value
    return value


@lru_cache(maxsize=1)
def get_client() -> ChainClient:
    if not settings.LEAKTRACE_ADDRESS:
        raise ChainError("LEAKTRACE_ADDRESS is not configured on the server.")
    return ChainClient(
        settings.RPC_URL, settings.LEAKTRACE_ADDRESS, settings.OPERATOR_PRIVATE_KEY, settings.CHAIN_ID
    )
