# -*- coding: utf-8 -*-
"""Настройки компилятора: бесплатное, покупка за монеты, учитель, кнопка на страницах."""
import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import coins, editor_look
from .models import CoinTransaction, Student, Task


class EditorLookTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user('kid', password='p')
        self.st = Student.objects.create(user=self.u, full_name='Сериков Алихан', school_class='7B')
        self.url = reverse('editor_settings')
        self.client.force_login(self.u)

    def post(self, **d):
        return self.client.post(self.url, json.dumps(d), content_type='application/json').json()

    def grant(self, n):
        CoinTransaction.objects.create(student=self.st, key='grant:t', kind='grant', amount=n, at=timezone.now())

    def test_free_settings_saved(self):
        d = self.post(look={'theme': 'day', 'size': 99, 'wrap': True, 'font': 'jet'})
        self.assertEqual((d['look']['theme'], d['look']['size'], d['look']['wrap'], d['look']['font']), ('day', 26, True, 'jet'))
        self.st.refresh_from_db()
        self.assertEqual(self.st.editor_look, d['look'])

    def test_paid_needs_purchase(self):
        self.assertEqual(self.post(look={'theme': 'cosmos'})['look']['theme'], 'night')
        self.assertEqual(self.post(buy='theme:cosmos')['error'], 'coins')
        self.grant(500)
        d = self.post(buy='theme:cosmos')
        self.assertEqual((d['ok'], d['look']['theme'], d['balance']), (True, 'cosmos', 100))
        self.assertEqual(self.post(buy='theme:cosmos')['balance'], 100)          # второй раз монеты не берём
        coins.sync(self.st)
        self.assertIn('theme:cosmos', editor_look.owned(self.st))
        self.post(look={'theme': 'day'})
        self.assertEqual(self.post(look={'theme': 'cosmos'})['look']['theme'], 'cosmos')

    def test_garbage(self):
        for body in ('[]', 'x', '{"look": 5}', '{"look": {"theme": ["a"], "size": "9"}}', '{"buy": "theme:zzz"}', '{"buy": 7}'):
            self.assertEqual(self.client.post(self.url, body, content_type='application/json').status_code, 200, body)

    def test_pages(self):
        t = Task.objects.create(title='Т', level='A', description='x', input_example='1', output_example='1')
        self.assertContains(self.client.get(reverse('profile')), self.url)
        self.assertContains(self.client.get(self.url), 'Настройки компилятора')
        self.assertContains(self.client.get(reverse('task_detail', args=[t.id])), 'data-link="1"')
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_teacher_has_all(self):
        self.client.force_login(User.objects.create_user('t', password='p', is_staff=True))
        self.assertEqual(self.post(look={'theme': 'neon'})['look']['theme'], 'neon')
        self.assertContains(self.client.get(self.url), '"theme": "neon"')
