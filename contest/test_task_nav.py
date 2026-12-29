# -*- coding: utf-8 -*-
"""Кнопки «Предыдущая / Следующая задача» на странице задачи."""
from urllib.parse import quote

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Course, Student, Submission, Subtopic, Tag, Task, Topic


class TaskNavTests(TestCase):
    def setUp(self):
        self.st = Student.objects.create(user=User.objects.create_user('kid', password='p'), full_name='А Б', school_class='7B')
        self.tag = Tag.objects.create(name='нав')
        mk = lambda title, level='A', **k: Task.objects.create(title=title, level=level, description='x', input_example='1', output_example='1', **k)
        self.a, self.b, self.c = mk('Н1'), mk('Н2'), mk('Н3', 'B')
        self.hid = mk('Н0', hidden=True, exam_only=True)
        for t in (self.a, self.b, self.c, self.hid):
            t.tags.add(self.tag)
        self.back = reverse('all_tasks') + f'?tag={self.tag.id}'
        self.client.force_login(self.st.user)

    def nav(self, task, back=''):
        r = self.client.get(reverse('task_detail', args=[task.id]) + (f'?back={quote(back, safe="")}' if back else ''))
        n = r.context['nav']
        return n and (getattr(n['prev'], 'title', None), getattr(n['next'], 'title', None), n['pos'], n['total'])

    def test_catalog_with_filter(self):
        self.assertEqual(self.nav(self.a, self.back), (None, 'Н2', 1, 3))         # банк СОР не показываем
        self.assertEqual(self.nav(self.b, self.back), ('Н1', 'Н3', 2, 3))
        self.assertEqual(self.nav(self.c, self.back), ('Н2', None, 3, 3))
        self.client.get(self.back)                                                # фильтр запомнен и без ?back
        self.assertEqual(self.nav(self.b), ('Н1', 'Н3', 2, 3))

    def test_unsolved_filter_skips_solved(self):
        Submission.objects.create(student=self.st, task=self.b, status='DONE', score=10, is_graded=True)
        self.assertEqual(self.nav(self.a, self.back + '&status=unsolved')[1], 'Н3')

    def test_course_order_and_back_link_kept(self):
        course = Course.objects.create(name='К', is_visible=True)
        t1 = Topic.objects.create(course=course, name='1', order=1)
        t2 = Topic.objects.create(course=course, name='2', order=2)
        sub = Subtopic.objects.create(topic=t2, name='s')
        t1.tasks.add(self.c)
        sub.tasks.add(self.a)
        back = reverse('course_detail', args=[course.id])
        self.assertEqual(self.nav(self.c, back), (None, 'Н1', 1, 2))
        h = self.client.get(reverse('task_detail', args=[self.c.id]) + f'?back={back}').content.decode()
        self.assertIn(f'/task/{self.a.id}/?back={quote(back, safe="")}', h)
        self.assertEqual(self.nav(self.b, back), None)                            # задачи нет в курсе — кнопок нет

    def test_guest_and_teacher(self):
        self.client.logout()
        self.assertEqual(self.nav(self.a, self.back), (None, 'Н2', 1, 3))
        self.client.force_login(User.objects.create_superuser('b', password='p'))
        self.assertEqual(self.nav(self.a, self.back)[3], 4)
