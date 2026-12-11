from django.conf import settings
from django.db import migrations, models


def copy_files_into_db(apps, schema_editor):
    DatasetFile = apps.get_model("core", "DatasetFile")
    for df in DatasetFile.objects.all():
        try:
            df.content = (settings.BASE_DIR / "media" / df.file.name).read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            df.content = b""
        df.save(update_fields=["content"])


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [
        migrations.AddField(model_name="datasetfile", name="content", field=models.BinaryField(default=b"")),
        migrations.RunPython(copy_files_into_db, migrations.RunPython.noop),
        migrations.RemoveField(model_name="datasetfile", name="file"),
    ]
