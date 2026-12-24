"""Адвент-календарь 2027: 8 задач (24–31 декабря) с тегом «Адвент 2027». Скрыты из каталога — открываются в календаре."""
import json
import os

from django.db import migrations

TAG = 'Адвент 2027'


def forwards(apps, schema_editor):
    Task = apps.get_model('contest', 'Task')
    Tag = apps.get_model('contest', 'Tag')
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'advent27_tasks.json')
    with open(path, encoding='utf-8') as f:
        items = json.load(f)
    tag, _ = Tag.objects.get_or_create(name=TAG)
    for it in items:
        if Task.objects.filter(title=it['title'], tags=tag).exists():
            continue
        t = Task.objects.create(
            title=it['title'], title_kk=it['title_kk'], level=it['level'], description=it['description'],
            description_kk=it['description_kk'], input_example=it['input_example'], output_example=it['output_example'],
            input_example_kk=it['input_example'], output_example_kk=it['output_example'], test_cases=it['test_cases'],
            hidden=True)
        t.tags.add(tag)


class Migration(migrations.Migration):
    dependencies = [('contest', '0128_ny27_tasks')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
