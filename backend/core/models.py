"""Data layer. Only this module and services touch the DB.

Dataset and License are projections of onchain events (built by the indexer).
DatasetFile, AccessGrant and LeakReport are offchain records the gateway owns.
"""

from django.db import models


class DatasetFile(models.Model):
    """A file uploaded by a data owner before registering its hash onchain."""

    content_hash = models.CharField(max_length=66, unique=True)  # 0x + keccak256 hex
    name = models.CharField(max_length=200)
    content = models.BinaryField()  # stored in Postgres so it survives ephemeral hosting disks
    uploaded_at = models.DateTimeField(auto_now_add=True)


class Dataset(models.Model):
    dataset_id = models.PositiveBigIntegerField(unique=True)
    owner = models.CharField(max_length=42)
    content_hash = models.CharField(max_length=66)
    uri = models.TextField(blank=True)
    price = models.DecimalField(max_digits=78, decimal_places=0)
    license_duration = models.PositiveBigIntegerField()
    active = models.BooleanField(default=True)
    created_tx = models.CharField(max_length=66)

    @property
    def file(self) -> DatasetFile | None:
        return DatasetFile.objects.filter(content_hash=self.content_hash).first()


class License(models.Model):
    license_id = models.PositiveBigIntegerField(unique=True)
    dataset = models.ForeignKey(Dataset, on_delete=models.PROTECT, related_name="licenses")
    holder = models.CharField(max_length=42)  # current ERC-721 owner
    original_licensee = models.CharField(max_length=42)
    expires_at = models.PositiveBigIntegerField()  # unix seconds
    revoked = models.BooleanField(default=False)
    purpose = models.TextField(blank=True)
    price_paid = models.DecimalField(max_digits=78, decimal_places=0, default=0)
    created_tx = models.CharField(max_length=66)


class AccessGrant(models.Model):
    """Which fingerprinted copy went to which account. Secret: never exposed by the API."""

    license = models.ForeignKey(License, on_delete=models.PROTECT, related_name="grants")
    accessor = models.CharField(max_length=42)
    canary_token = models.CharField(max_length=32, unique=True)
    file_hash = models.CharField(max_length=66)
    tx_hash = models.CharField(max_length=66)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["license", "accessor"], name="one_grant_per_accessor")]


class LeakReport(models.Model):
    license = models.ForeignKey(License, on_delete=models.PROTECT, related_name="leaks")
    accessor = models.CharField(max_length=42)
    evidence_hash = models.CharField(max_length=66)
    matched_tokens = models.PositiveIntegerField()
    tx_hash = models.CharField(max_length=66)
    created_at = models.DateTimeField(auto_now_add=True)


class ChainEvent(models.Model):
    """Raw log store. (tx_hash, log_index) is unique, which makes indexing idempotent."""

    tx_hash = models.CharField(max_length=66)
    log_index = models.PositiveIntegerField()
    block_number = models.PositiveBigIntegerField()
    name = models.CharField(max_length=64)
    args = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tx_hash", "log_index"], name="unique_log")]
        ordering = ["-block_number", "-log_index"]


class IndexerState(models.Model):
    key = models.CharField(max_length=64, unique=True)
    last_block = models.BigIntegerField(default=-1)
