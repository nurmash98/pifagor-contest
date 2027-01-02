import json
import tempfile
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Course, Student, Tag, Task, Teacher, Topic, VideoLesson

MP4 = b'\x00\x00\x00\x18ftypmp42' + bytes(range(256)) * 20


class VideoTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        o = override_settings(VIDEO_DIR=tmp.name)
        o.enable()
        self.addCleanup(o.disable)
        self.course = Course.objects.create(name='Python основы', is_visible=True)
        self.other = Course.objects.create(name='Чужой курс')
        self.topic = Topic.objects.create(course=self.course, name='Цикл FOR')
        self.foreign = Topic.objects.create(course=self.other, name='Тема')
        self.t = User.objects.create_user('t', password='p', is_staff=True)
        teacher, _ = Teacher.objects.get_or_create(user=self.t)
        teacher.courses.add(self.course)
        self.pupil = User.objects.create_user('s', password='p')
        Student.objects.update_or_create(user=self.pupil, defaults={'school_class': '7A'})

    def key(self):
        self.client.force_login(self.t)
        k = self.client.post(reverse('videos'), {'action': 'key'}).context['new_key']
        self.client.logout()
        return {'HTTP_AUTHORIZATION': f'Bearer {k}'}

    def add(self, h, **extra):
        return self.client.post('/api/videos/', {'title': 'Урок', 'file': SimpleUploadedFile('a.mp4', MP4), 'topic': [self.topic.id, self.foreign.id], **extra}, **h)

    def test_api(self):
        self.assertEqual(self.client.get('/api/videos/').status_code, 401)
        h = self.key()
        self.assertEqual([t['id'] for t in self.client.get('/api/videos/', **h).json()['topics']], [self.topic.id])
        r = self.add(h, chapters=json.dumps([{'t': 5, 'title': 'Начало'}, {'t': 'x', 'title': 'нет'}]), duration='61')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()['topics'], [self.topic.id])          # чужая тема не принята
        self.assertEqual(r.json()['chapters'], [{'t': 5, 'title': 'Начало', 'task': None}])
        self.assertEqual(self.client.post('/api/videos/', {'title': 'x', 'file': SimpleUploadedFile('a.mp4', b'<html>hello</html>')}, **h).status_code, 400)
        vid = r.json()['id']
        self.client.force_login(self.pupil)
        self.assertContains(self.client.get(reverse('course_detail', args=[self.course.id])), reverse('video_file', args=[vid]))
        self.client.logout()
        self.assertEqual(self.client.delete(f'/api/videos/{vid}/', **h).status_code, 200)
        self.assertFalse(VideoLesson.objects.filter(id=vid).exists())

    def test_range_and_access(self):
        vid = self.add(self.key()).json()['id']
        url = reverse('video_file', args=[vid])
        self.client.force_login(self.pupil)
        r = self.client.get(url, HTTP_RANGE='bytes=4-11')
        self.assertEqual((r.status_code, b''.join(r.streaming_content), r['Content-Range']), (206, b'ftypmp42', f'bytes 4-11/{len(MP4)}'))
        self.assertEqual(self.client.get(url, HTTP_RANGE='bytes=999999-').status_code, 416)
        self.course.is_visible = False
        self.course.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_page_is_for_teachers_and_foreign_topics_stay(self):
        self.client.force_login(self.pupil)
        self.assertEqual(self.client.get(reverse('videos')).status_code, 302)
        v = VideoLesson.objects.filter(bundled=True).first()
        v.topics.set([self.foreign])
        self.client.force_login(self.t)
        self.assertEqual(self.client.get(reverse('videos')).status_code, 200)
        self.client.post(reverse('videos'), {'action': 'topics', 'id': v.id, 'topic': [self.topic.id]})
        self.assertEqual(set(v.topics.all()), {self.foreign, self.topic})
        self.client.post(reverse('videos'), {'action': 'delete', 'id': v.id})
        self.assertTrue(VideoLesson.objects.filter(id=v.id).exists())

    def test_first_lessons_find_topics(self):
        tag, _ = Tag.objects.get_or_create(name='while')
        t = Task.objects.create(title='w', level='A', description='d', input_example='1', output_example='1', test_cases=[])
        t.tags.add(tag)
        by_tag = Topic.objects.create(course=self.course, name='Повторяем, пока можем')
        by_tag.tasks.add(t)
        import_module('contest.migrations.0136_first_video_lessons').forward(apps, None)
        self.assertEqual(VideoLesson.objects.filter(bundled=True).count(), 4)
        self.assertEqual([v.filename for v in self.topic.videos.all()], ['cikl-for-3d.mp4'])
        self.assertEqual([v.filename for v in by_tag.videos.all()], ['cikl-while-3d.mp4'])
        self.assertFalse(self.foreign.videos.exists())

    def test_new_3d_lessons_replace_old_and_while_topic_appears(self):
        last = Topic.objects.create(course=self.course, name='Списки', order=self.topic.order + 1)
        VideoLesson.objects.filter(bundled=True).delete()
        old = VideoLesson.objects.create(title='старое', filename='cikl-for.mp4', bundled=True)
        old.topics.add(self.topic)
        run = import_module('contest.migrations.0137_video_lessons_3d').forward
        run(apps, None)
        run(apps, None)                                                # второй запуск ничего не дублирует
        old.refresh_from_db()
        self.assertEqual((old.filename, list(old.topics.all())), ('cikl-for-3d.mp4', [self.topic]))
        self.assertEqual(VideoLesson.objects.filter(bundled=True).count(), 4)
        self.assertEqual([t.name for t in self.course.topics.order_by('order')], ['Цикл FOR', 'Цикл while', 'Списки'])
        self.assertEqual([v.filename for v in self.course.topics.get(name='Цикл while').videos.all()], ['cikl-while-3d.mp4'])
        self.client.force_login(self.pupil)
        r = self.client.get(reverse('course_detail', args=[self.course.id]))
        self.assertContains(r, 'cikl-while-3d')

    def test_while_topic_gets_tasks_by_steps(self):
        topic = Topic.objects.create(course=self.course, name='Цикл while', order=9)
        mine = Task.objects.create(title='моя', level='A', description='d', input_example='1', output_example='1', test_cases=[])
        topic.tasks.add(mine)
        run = import_module('contest.migrations.0138_while_topic_tasks').forward
        run(apps, None)
        run(apps, None)
        subs = list(topic.subtopics.order_by('order'))
        self.assertEqual(len(subs), 7)
        self.assertEqual(subs[4].tasks.count(), 4)
        self.assertEqual(list(subs[6].tasks.all()), [mine])
        self.assertEqual(Task.objects.filter(title='Лифт на 400 кг').count(), 1)
        self.assertEqual(subs[4].tasks.get(title='Код от сейфа').test_cases[0]['output'], '3')
        self.client.force_login(self.pupil)
        self.assertContains(self.client.get(reverse('course_detail', args=[self.course.id])), 'break: выйти из цикла')
