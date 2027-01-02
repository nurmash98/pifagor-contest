"""Курс «Python основы», тема «Цикл while»: задачи по подтемам в том же порядке, что в видеоуроке.
Задачи берём из каталога (тег while, только на числа), новые — четыре на break (data/while_break_tasks.json)."""
import json
import os

from django.db import migrations

PARTS = [
    ('Первый цикл while', ['Считаем до N', 'Таймер: минус 5', 'Чётные числа до N', 'Кратные трём до N', 'Считаем десятками',
                           'Числа в одну строку', 'Обратный отсчёт ракеты']),
    ('Копилка и счётчик', ['Копилка по дням', 'Копилка: сколько дней', 'Сколько дней копить', 'Сумма чисел от 1 до N', 'Два в степени N',
                           'Степени двойки до N', 'Сколько раз делится на 2', 'Целочисленное деление вычитанием', 'Сумма ряда до превышения']),
    ('Цифры числа', ['Количество цифр числа', 'Сумма цифр числа', 'Первая цифра числа', 'Разворот числа (while)', 'Число-палиндром', 'Цифровой корень']),
    ('Ввод до стоп-числа', ['Сумма оценок до нуля', 'Сумма до отрицательного числа', 'Максимум и его позиция']),
    ('break: выйти из цикла', None),
    ('Задачи посложнее', ['НОД по алгоритму Евклида', 'Гипотеза Коллатца', 'НОК двух чисел', 'Первое число Фибоначчи больше N', 'Следующее простое число']),
]


def forward(apps, schema_editor):
    Task, Tag, Topic, Subtopic = (apps.get_model('contest', m) for m in ('Task', 'Tag', 'Topic', 'Subtopic'))
    topic = Topic.objects.filter(course__name__iexact='Python основы', name__icontains='while').order_by('order', 'id').first()
    if topic is None:
        return
    tag, _ = Tag.objects.get_or_create(name='while')
    with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'while_break_tasks.json'), encoding='utf-8') as f:
        items = json.load(f)
    fresh = []
    for item in items:
        task = Task.objects.filter(title=item['title'], tags=tag).first()
        if task is None:
            task = Task.objects.create(input_example_kk=item['input_example'], output_example_kk=item['output_example'], **item)
            task.tags.add(tag)
        fresh.append(task)
    own = list(topic.tasks.all())                        # при подтемах свои задачи темы не показываются — не теряем их
    start = topic.subtopics.count()
    for n, (name, titles) in enumerate(PARTS):
        sub = topic.subtopics.filter(name=name).first() or Subtopic.objects.create(topic=topic, name=name, order=start + n)
        tasks = fresh if titles is None else list(Task.objects.filter(title__in=titles, tags=tag, hidden=False))
        sub.tasks.add(*tasks)
        print(f'  while / {name}: {len(tasks)}' + (f' из {len(titles)}' if titles and len(tasks) != len(titles) else ''))
    placed = set(Task.objects.filter(subtopics__topic=topic).values_list('id', flat=True))
    rest = [t for t in own if t.id not in placed]
    if rest:
        Subtopic.objects.create(topic=topic, name='Другие задачи', order=start + len(PARTS)).tasks.add(*rest)


class Migration(migrations.Migration):
    dependencies = [('contest', '0137_video_lessons_3d')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
