"""Обновления опубликованных игр больше не проверяются — уже отправленные на проверку публикуем сразу."""
from django.db import migrations

FIELDS = ('title', 'description', 'how_to_play', 'subject', 'grade', 'html', 'kind', 'url', 'blob_name')


def forwards(apps, schema_editor):
    Game = apps.get_model('contest', 'WorkshopGame')
    for g in Game.objects.filter(status='published', upd_status='pending'):
        for k in FIELDS:
            if k in (g.upd or {}):
                setattr(g, k, g.upd[k])
        if g.upd_blob:
            g.blob, g.blob_ver = g.upd_blob, g.blob_ver + 1
        g.version += 1
        g.upd, g.upd_blob, g.upd_status, g.upd_comment = None, None, '', ''
        g.save()


class Migration(migrations.Migration):
    dependencies = [('contest', '0125_startup_votes')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
