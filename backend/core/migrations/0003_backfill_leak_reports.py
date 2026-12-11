from django.db import migrations


def backfill(apps, schema_editor):
    """Create LeakReport rows for LeakReported events indexed before the indexer projected them."""
    ChainEvent = apps.get_model("core", "ChainEvent")
    License = apps.get_model("core", "License")
    LeakReport = apps.get_model("core", "LeakReport")
    for ev in ChainEvent.objects.filter(name="LeakReported"):
        lic = License.objects.filter(license_id=int(ev.args["licenseId"])).first()
        if lic and not LeakReport.objects.filter(tx_hash=ev.tx_hash).exists():
            LeakReport.objects.create(
                license=lic,
                accessor=ev.args["accessor"],
                evidence_hash=ev.args["evidenceHash"],
                matched_tokens=0,
                tx_hash=ev.tx_hash,
            )


class Migration(migrations.Migration):
    dependencies = [("core", "0002_datasetfile_content")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
