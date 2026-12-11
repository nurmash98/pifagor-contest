"""Курс «Python основы», тема «Цикл FOR» / «break, continue и else»: убираем задачи со строками
(«Стоп-слово», «Только буквы») и ставим вместо них задачи на числа того же уровня. Сами старые задачи не удаляются."""
import json
import os

from django.db import migrations

REMOVE = ['Стоп-слово', 'Только буквы']


def _subtopics(apps):
    Subtopic = apps.get_model('contest', 'Subtopic')
    return Subtopic.objects.filter(topic__name__icontains='FOR', name__icontains='break')


def forward(apps, schema_editor):
    Task = apps.get_model('contest', 'Task')
    Tag = apps.get_model('contest', 'Tag')
    subs = list(_subtopics(apps))
    if not subs:
        return
    tag = Tag.objects.filter(name='for').first()
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'for_numbers_tasks.json')
    with open(path, encoding='utf-8') as f:
        items = json.load(f)
    new = []
    for item in items:
        task = Task.objects.filter(title=item['title'], level=item['level']).first()
        if not task:
            task = Task.objects.create(
                title=item['title'], level=item['level'], description=item['description'],
                input_example=item['input_example'], output_example=item['output_example'],
                test_cases=item['test_cases'], title_kk=item['title_kk'], description_kk=item['description_kk'],
                input_example_kk=item['input_example'], output_example_kk=item['output_example'])
            if tag:
                task.tags.add(tag)
        new.append(task)
    for sub in subs:
        for old in sub.tasks.filter(title__in=REMOVE):
            sub.tasks.remove(old)
        sub.tasks.add(*new)


def backward(apps, schema_editor):
    Task = apps.get_model('contest', 'Task')
    for sub in _subtopics(apps):
        sub.tasks.add(*Task.objects.filter(title__in=REMOVE, tags__name='for'))


class Migration(migrations.Migration):
    dependencies = [('contest', '0117_island_tasks_only')]
    operations = [migrations.RunPython(forward, backward)]
