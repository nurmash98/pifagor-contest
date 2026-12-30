"""Первые четыре видеоурока (static/video/, описание в data/video_lessons.json) — в подходящие темы курсов по Python.
В каждом курсе на урок берём одну тему: по названию, а если названия не подошли — где больше половины задач с нужным тегом."""
import json
import os
import re

from django.db import migrations

NAMES = {'input/output': r'ввод|вывод|input|print', 'if/else': r'услов|ветвл|\bif\b', 'for': r'\bfor\b', 'while': r'\bwhile\b'}


def pick(course, tag):
    best, score = None, 0
    for topic in course.topics.order_by('order', 'id'):
        tasks = {t.id: t for t in topic.tasks.all()}
        for sub in topic.subtopics.all():
            tasks.update({t.id: t for t in sub.tasks.all()})
        share = sum(t.tags.filter(name=tag).exists() for t in tasks.values()) / len(tasks) if tasks else 0
        named = bool(re.search(NAMES[tag], topic.name, re.I))
        if not named and any(re.search(r, topic.name, re.I) for r in NAMES.values()):
            continue                                     # название явно про другой урок
        value = share + (2 if named else 0)
        if (named or share > .5) and value > score:
            best, score = topic, value
    return best


def forward(apps, schema_editor):
    Course, Task, Video = (apps.get_model('contest', m) for m in ('Course', 'Task', 'VideoLesson'))
    with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'video_lessons.json'), encoding='utf-8') as f:
        items = json.load(f)
    for item in items:
        chapters = []
        for c in item['chapters']:
            task = Task.objects.filter(title=c['task']).order_by('id').first() if c['task'] else None
            chapters.append({'t': c['t'], 'title': c['title'], 'task': task.id if task else None})
        video, _ = Video.objects.update_or_create(filename=item['filename'], defaults={
            'title': item['title'], 'bundled': True, 'duration': item['duration'], 'chapters': chapters})
        for course in Course.objects.filter(name__iregex=r'python|питон'):
            topic = pick(course, item['tag'])
            if topic:
                video.topics.add(topic)
                print(f'  видео «{item["title"]}» → {course.name}: {topic.name}')


def backward(apps, schema_editor):
    apps.get_model('contest', 'VideoLesson').objects.filter(bundled=True).delete()


class Migration(migrations.Migration):
    dependencies = [('contest', '0135_video_lessons')]
    operations = [migrations.RunPython(forward, backward)]
