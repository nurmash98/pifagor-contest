"""Видеоуроки пересняты в 3D с новой озвучкой: те же записи (и те же темы), новые файлы и главы.
В курсе «Python основы» не было темы про while — создаём её сразу после цикла for."""
import json
import os

from django.db import migrations
from django.db.models import F


def forward(apps, schema_editor):
    Course, Task, Topic, Video = (apps.get_model('contest', m) for m in ('Course', 'Task', 'Topic', 'VideoLesson'))
    with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'video_lessons.json'), encoding='utf-8') as f:
        items = json.load(f)
    videos = {}
    for item in items:
        video = Video.objects.filter(filename__in=[item['old'], item['filename']]).first() or Video()
        chapters = []
        for c in item['chapters']:
            task = Task.objects.filter(title=c['task'], hidden=False).order_by('id').first() if c['task'] else None
            chapters.append({'t': c['t'], 'title': c['title'], 'task': task.id if task else None})
        video.title, video.filename, video.bundled = item['title'], item['filename'], True
        video.duration, video.chapters = item['duration'], chapters
        video.save()
        videos[item['tag']] = video
    for course in Course.objects.filter(name__iexact='Python основы'):
        if videos['while'].topics.filter(course=course).exists():
            continue
        topic = course.topics.filter(name__iregex=r'while').order_by('order', 'id').first()
        if topic is None:
            after = videos['for'].topics.filter(course=course).order_by('order', 'id').last() or course.topics.order_by('order', 'id').last()
            order = after.order if after else 0
            course.topics.filter(order__gt=order).update(order=F('order') + 1)
            topic = Topic.objects.create(course=course, name='Цикл while', order=order + 1)
        videos['while'].topics.add(topic)
        print(f'  видео «Цикл while» → {course.name}: {topic.name}')


class Migration(migrations.Migration):
    dependencies = [('contest', '0136_first_video_lessons')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
