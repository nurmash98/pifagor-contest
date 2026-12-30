# -*- coding: utf-8 -*-
"""Вставленный код на странице «Подозрительные аккаунты»."""
from datetime import datetime, timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Attempt, Student, Submission, Task, Teacher
from .moderation_views import pasted_solves

CODE = 'n = int(input())\ns = 0\nfor i in range(1, n + 1):\n    if i % 2 == 0:\n        s = s + i\nprint(s)\nprint(n)\n'


class PastedTests(TestCase):
    def setUp(self):
        cache.clear()
        self.day = timezone.make_aware(datetime(2026, 12, 5, 12))
        self.t = User.objects.create_user('pt', password='p', is_staff=True)
        Teacher.objects.create(user=self.t, full_name='Уч', classes='7A')
        self.client.force_login(self.t)

    def kid(self, name, tries, tasks=6, at=None, cls='7A'):
        """tries — нажатия по попыткам каждой задачи; последняя попытка на 10."""
        u = User.objects.create_user('u' + str(User.objects.count()), password='p')
        st = Student.objects.create(user=u, full_name=name, school_class=cls)
        for i in range(tasks):
            t = Task.objects.create(title=f'Т{i}', level='A', description='x')
            s = Submission.objects.create(student=st, task=t, code=CODE, score=10)
            for n, k in enumerate(tries, 1):
                Attempt.objects.create(submission=s, number=n, code=CODE, score=10 if n == len(tries) else 0, key_count=k,
                                       submitted_at=(at or self.day) + timedelta(minutes=i * 10 + n))
        return st

    def test_rules(self):
        paste, typed, fixed, unknown = self.kid('Вставил', [2]), self.kid('Набрал', [120]), self.kid('Поправил', [120, 1]), self.kid('Неизвестно', [None])
        old = self.kid('Ноябрь', [2], at=self.day - timedelta(days=10))
        r = pasted_solves(Student.objects.all())
        self.assertEqual((r[paste.id]['solved'], len(r[paste.id]['items'])), (6, 6))
        for st in (typed, fixed, unknown, old):
            self.assertNotIn(st.id, r, st.full_name)

    def test_page(self):
        self.kid('Много Вставок', [2])
        self.kid('Мало Вставок', [2], tasks=2)
        self.kid('Чужой Класс', [2], cls='9Z')
        r = self.client.get(reverse('suspicious_students'))
        self.assertContains(r, 'Много Вставок')
        self.assertContains(r, '6 из 6 решённых')
        self.assertNotContains(r, 'Мало Вставок')
        self.assertNotContains(r, 'Чужой Класс')
        r = self.client.get(reverse('suspicious_students') + '?paste=all')
        self.assertContains(r, 'Мало Вставок')
        self.assertNotContains(r, 'Чужой Класс')
