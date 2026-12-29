# -*- coding: utf-8 -*-
"""Новый дизайн: кому включён, главный экран, обои, СОР, вход."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import NoReverseMatch, get_resolver, reverse
from django.utils import timezone

from . import cheer, coins, walls
from .models import CoinTransaction, Exam, ExamAttempt, SiteSettings, Student, Submission, Tag, Task, Teacher


class NewDesignTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user('kid', password='p')
        self.st = Student.objects.create(user=self.u, full_name='Сериков Алихан', school_class='7B')
        self.t = User.objects.create_user('teach', password='p', is_staff=True)
        Teacher.objects.create(user=self.t, classes='7B')
        self.a = User.objects.create_superuser('boss', password='p')
        tag = Tag.objects.create(name='циклы-тест')
        self.tasks = [Task.objects.create(title=f'Моя задача {i}', level='A', description='x', input_example='1', output_example='1') for i in range(3)]
        for x in self.tasks:
            x.tags.add(tag)

    def mode(self, m, sale=False):
        s = SiteSettings.get()
        s.new_design, s.walls_sale = m, sale
        s.save()

    def html(self, user, url='/'):
        self.client.force_login(user)
        return self.client.get(url, follow=True).content.decode()

    def test_switch(self):
        self.assertNotIn('os-dock', self.html(self.u))                  # по умолчанию — старый дизайн
        self.assertIn('Каталог', self.html(self.u))
        for m, kid, teacher, boss in (('admin', 0, 0, 1), ('staff', 0, 1, 1), ('all', 1, 1, 1), ('off', 0, 0, 0)):
            self.mode(m)
            for user, on in ((self.u, kid), (self.t, teacher), (self.a, boss)):
                self.assertEqual('os-dock' in self.html(user), bool(on), (m, user.username))

    def test_settings_only_admin(self):
        self.client.force_login(self.t)
        self.assertEqual(self.client.post(reverse('design_settings'), {'new_design': 'all'}).status_code, 302)
        self.assertEqual(SiteSettings.get().new_design, 'off')
        self.client.force_login(self.a)
        self.client.post(reverse('design_settings'), {'new_design': 'staff', 'walls_sale': '1'})
        s = SiteSettings.get()
        self.assertEqual((s.new_design, s.walls_sale), ('staff', True))

    def test_home_continue_and_progress(self):
        self.mode('all')
        Submission.objects.create(student=self.st, task=self.tasks[0], status='DONE', score=10, is_graded=True, last_submitted_at=timezone.now() - timedelta(days=1))
        Submission.objects.create(student=self.st, task=self.tasks[1], status='IN_PROGRESS', score=4, is_graded=True, last_submitted_at=timezone.now())
        h = self.html(self.u)
        self.assertIn('Алихан,', h)
        self.assertIn('Моя задача 1', h)
        self.assertIn('Продолжить', h)
        self.assertIn('33%', h)

    def test_other_class_exam_hidden(self):
        self.mode('all')
        at = timezone.now() + timedelta(days=3)
        Exam.objects.create(kind='SOR', title='a', school_class='7B', start_at=at, duration_minutes=40)
        Exam.objects.create(kind='SOCH', title='b', school_class='9A', start_at=at, duration_minutes=40)
        h = self.html(self.u)
        self.assertIn('"t": "СОР"', h)
        self.assertNotIn('"t": "СОЧ"', h)
        self.assertNotIn('СОЧ 9A', self.html(self.t))
        self.assertIn('СОЧ 9A', self.html(self.a))

    def test_exam_locks_home(self):
        self.mode('all')
        e = Exam.objects.create(kind='SOR', title='a', school_class='7B', start_at=timezone.now() - timedelta(minutes=5), duration_minutes=40)
        e.tasks.add(self.tasks[0])
        ExamAttempt.objects.create(exam=e, student=self.st, started_at=timezone.now())
        self.client.force_login(self.u)
        for url in ('/', reverse('all_tasks')):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302)
            self.assertIn('exam', r.url)
        self.assertNotIn('os-dock', self.client.get(reverse('shop')).content.decode())

    def test_walls_free_then_sale(self):
        self.mode('all')
        self.client.force_login(self.u)
        self.client.post(reverse('wall_set'), {'wall': '4'})
        self.st.refresh_from_db()
        self.assertEqual((self.st.wallpaper, walls.owned(self.st)), ('4', {'1', '2', '3', '4'}))
        self.assertEqual(coins.balance(self.st), 0)
        self.mode('all', sale=True)
        self.client.post(reverse('wall_set'), {'wall': '1'})
        self.client.post(reverse('wall_set'), {'wall': '4'})          # взятые бесплатно остались
        self.client.post(reverse('wall_set'), {'wall': '5'})          # на эти монет нет
        self.st.refresh_from_db()
        self.assertEqual((self.st.wallpaper, '5' in walls.owned(self.st)), ('4', False))
        CoinTransaction.objects.create(student=self.st, key='grant:1', kind='grant', amount=500, at=timezone.now())
        self.client.post(reverse('wall_set'), {'wall': '5'})
        self.client.post(reverse('wall_set'), {'wall': '5'})
        self.client.post(reverse('wall_set'), {'wall': 'zzz'})
        self.st.refresh_from_db()
        self.assertEqual((self.st.wallpaper, coins.balance(self.st)), ('5', 0))

    def test_login_goes_home(self):
        self.assertEqual(self.client.post(reverse('login'), {'username': 'kid', 'password': 'p'}).url, reverse('all_tasks'))
        self.client.logout()
        self.mode('all')
        self.assertEqual(self.client.post(reverse('login'), {'username': 'kid', 'password': 'p'}).url, '/')

    def test_cheer_matches_result(self):
        for n, kind in ((5, 'ok'), (2, 'part'), (0, 'no')):
            self.assertIn(cheer.for_tests(n, 5), cheer.words(kind))
        self.assertTrue(all(len(p) == 2 and all(p) for w in cheer.WORDS.values() for p in w))

    def test_all_pages_open(self):
        """Все страницы без параметров открываются в новом дизайне у каждой роли."""
        self.mode('all')
        for user in (self.u, self.t, self.a):
            self.client.force_login(user)
            for name in {k for k in get_resolver().reverse_dict if isinstance(k, str)} - {'logout'}:
                try:
                    url = reverse(name)
                except NoReverseMatch:
                    continue
                self.assertLess(self.client.get(url).status_code, 500, (user.username, name))

    def test_school_calendar(self):
        from datetime import date
        from . import school_year
        rows = school_year.dates('kk')
        for r in rows:
            a, b = date.fromisoformat(r['d']), date.fromisoformat(r['b'])
            self.assertLessEqual(a, b)
            self.assertIn(r['k'], 'qvht')
            if r['k'] == 'q':
                self.assertLess(a.weekday(), 5)                # учебный день
        self.assertIn('Қысқы каникул', [r['t'] for r in rows])
