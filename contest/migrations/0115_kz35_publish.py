"""Публикация челленджа «Тәуелсіздік 35»: задачи становятся видимыми."""
from django.db import migrations


def forward(apps, schema_editor):
    apps.get_model('contest', 'Task').objects.filter(tags__name='Тәуелсіздік 35').update(hidden=False)


def backward(apps, schema_editor):
    apps.get_model('contest', 'Task').objects.filter(tags__name='Тәуелсіздік 35').update(hidden=True)


class Migration(migrations.Migration):
    dependencies = [('contest', '0114_kz35_tasks')]
    operations = [migrations.RunPython(forward, backward)]
