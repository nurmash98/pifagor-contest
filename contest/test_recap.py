from datetime import datetime
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import recap
from .models import Attempt, Student, Submission, Task, Teacher


def at(y, m, d, h=12):
    return timezone.make_aware(datetime(y, m, d, h))


class RecapTests(TestCase):
    def setUp(self):
        cache.clear()
        self.a = Student.objects.create(user=User.objects.create_user('rc1', password='p'), full_name='Ахметов Ерлан', school_class='7B')
        self.b = Student.objects.create(user=User.objects.create_user('rc2', password='p'), full_name='Ким Анна', school_class='7B')
        self.tasks = list(Task.objects.filter(hidden=False).order_by('id')[:6])

    def give(self, st, task, when, tries=1):
        sub = Submission.objects.create(student=st, task=task, score=10, is_graded=True, code='a = 1\nprint(a)\n')
        for i in range(tries):
            Attempt.objects.create(submission=sub, number=i + 1, code='x', submitted_at=when, score=10 if i == tries - 1 else 3)

    def test_student_stats(self):
        self.give(self.a, self.tasks[0], at(2026, 11, 3, 22), tries=4)
        self.give(self.a, self.tasks[1], at(2026, 11, 4, 22))
        self.give(self.a, self.tasks[2], at(2026, 11, 5, 23))
        self.give(self.a, self.tasks[3], at(2025, 12, 30))          # прошлый год — не считается
        self.give(self.b, self.tasks[0], at(2026, 10, 1))
        st = recap.student(self.a, fresh=True)
        self.assertEqual(st['solved'], 3)
        self.assertEqual(st['streak'], 3)
        self.assertEqual(st['months'][10], 3)
        self.assertEqual(st['hard']['tries'], 4)
        self.assertEqual(st['lines'], 6)
        self.assertEqual(st['class_rank'], 1)
        self.assertEqual(st['pct'], 100)
        self.assertEqual(st['first'], 'Ерлан')
        self.assertIn(st['persona']['title'], ('Исследователь',))

    def test_page_student_and_closed(self):
        self.give(self.a, self.tasks[0], at(2026, 11, 3))
        self.client.force_login(self.a.user)
        r = self.client.get(reverse('recap'))
        self.assertContains(r, 'Ерлан')
        self.assertContains(r, 'rc-slide')
        with mock.patch.object(recap, 'is_open', return_value=False):
            self.assertRedirects(self.client.get(reverse('recap')), reverse('all_tasks'), fetch_redirect_response=False)
        self.client.force_login(self.b.user)
        self.assertContains(self.client.get(reverse('recap')), 'только начинается')

    def test_teacher_view(self):
        self.give(self.a, self.tasks[0], at(2026, 11, 3))
        tu = User.objects.create_user('rct', password='p')
        Teacher.objects.create(user=tu, full_name='Учитель Рекапова', classes='7B')
        self.client.force_login(tu)
        r = self.client.get(reverse('recap'))
        self.assertContains(r, 'Итоги по классам')
        self.assertContains(r, 'Ахметов Ерлан')
        r = self.client.get(reverse('recap') + f'?student={self.a.id}')
        self.assertContains(r, 'Ерлан, это твой')


class RecapNavTests(TestCase):
    def test_staff_sees_recap_button(self):
        tu = User.objects.create_user('rcs', password='p', is_staff=True)
        self.client.force_login(tu)
        with mock.patch('django.utils.timezone.localdate', return_value=datetime(2026, 12, 24).date()):
            r = self.client.get(reverse('teacher_dashboard'))
        self.assertContains(r, reverse('recap'))
