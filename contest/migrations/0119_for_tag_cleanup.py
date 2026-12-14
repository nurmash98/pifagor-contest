"""Тег «for»: убираем задачи, где нужны строки или split(); в курсе «Цикл FOR» переносим задачи
с вложенными циклами в подтему «Вложенные циклы». «НОД перебором» и «Простые числа в диапазоне» —
ввод теперь по одному числу на строке (без split)."""
from django.db import migrations

STRING_TASKS = ['Шифр Цезаря', 'Буквы по одной', 'Сколько цифр в строке', 'Стоп-слово', 'Только буквы',
                'Разворот числа', 'НОД списка чисел', 'Олимп: Рост подписчиков']
ONE_PER_LINE = ['НОД перебором', 'Простые числа в диапазоне']
TO_NESTED = ['Числа по рядам', 'Простые числа от A до B']
LINE_RU = ' Каждое значение вводится на отдельной строке.'
LINE_KK = ' Әр мән жеке жолда енгізіледі.'


def forward(apps, schema_editor):
    Task = apps.get_model('contest', 'Task')
    Tag = apps.get_model('contest', 'Tag')
    Subtopic = apps.get_model('contest', 'Subtopic')
    tag = Tag.objects.filter(name='for').first()
    if not tag:
        return
    for t in Task.objects.filter(tags=tag, title__in=STRING_TASKS):
        t.tags.remove(tag)

    for t in Task.objects.filter(tags=tag, title__in=ONE_PER_LINE):
        if '\n' in (t.input_example or '').strip():
            continue
        fix = lambda s: '\n'.join((s or '').split()) + '\n'
        t.input_example = fix(t.input_example)
        t.input_example_kk = fix(t.input_example_kk or t.input_example)
        t.test_cases = [dict(c, input=fix(c.get('input'))) for c in (t.test_cases or [])]
        if LINE_RU.strip() not in t.description:
            t.description = t.description.rstrip() + LINE_RU
        if t.description_kk and LINE_KK.strip() not in t.description_kk:
            t.description_kk = t.description_kk.rstrip() + LINE_KK
        t.save()

    subs = Subtopic.objects.filter(topic__name__icontains='FOR')
    nested = subs.filter(name__icontains='Вложенные').first()
    if not nested:
        return
    for sub in subs.exclude(id=nested.id):
        for t in sub.tasks.filter(title__in=TO_NESTED):
            sub.tasks.remove(t)
            nested.tasks.add(t)


class Migration(migrations.Migration):
    dependencies = [('contest', '0118_for_numbers_only')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
