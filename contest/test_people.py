# -*- coding: utf-8 -*-
"""Страница ученика, поиск, подписки, лента."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .people_views import RANKS
from .models import Attempt, Follow, SiteSettings, Startup, Student, StudentBadge, Submission, Task, WorkshopGame


class PeopleTests(TestCase):
    def setUp(self):
        mk = lambda u, n, c: Student.objects.create(user=User.objects.create_user(u, password='p'), full_name=n, school_class=c)
        self.a, self.b, self.c = mk('aaa', 'Сериков Алихан', '7B'), mk('bbb', 'Әлиева Дана', '7B'), mk('ccc', 'Ким Артур', '8A')
        now = timezone.now()
        t = Task.objects.create(title='Т', level='A', description='x', input_example='1', output_example='1')
        s = Submission.objects.create(student=self.b, task=t, code='SECRET', is_graded=True, score=10, status='DONE')
        Attempt.objects.create(submission=s, number=1, code='SECRET', score=10, submitted_at=now)
        self.g = WorkshopGame.objects.create(author=self.c, title='Игра Змейка', description='d', subject='Инф', status='published', published_at=now)
        self.g.members.add(self.b)
        WorkshopGame.objects.create(author=self.b, title='Черновик игры', description='d', subject='Инф')
        Startup.objects.create(author=self.b, title='Умный дом', description='d', status='published', published_at=now)
        StudentBadge.objects.create(student=self.b, key=next(iter(RANKS)), awarded_at=now)
        self.client.force_login(self.a.user)
        self.url = reverse('person', args=[self.b.id])

    def test_person_page(self):
        r = self.client.get(self.url)
        for x in ('Әлиева Дана', 'Игра Змейка', 'Умный дом', 'Подписаться', 'Решено задач: 1'):
            self.assertContains(r, x)
        for x in ('SECRET', 'Черновик игры', 'bbb'):
            self.assertNotContains(r, x)

    def test_follow_and_feed(self):
        f = reverse('person_follow', args=[self.b.id])
        self.client.post(f, {'on': '1'})
        self.client.post(f, {'on': '1'})
        self.assertEqual(Follow.objects.count(), 1)
        r = self.client.get(reverse('people'))
        self.assertContains(r, 'Умный дом')
        self.assertContains(r, 'Мои подписки')
        self.client.force_login(self.b.user)
        self.assertContains(self.client.get(reverse('people')), '<em>новый</em>')
        self.assertNotContains(self.client.get(reverse('people')), '<em>новый</em>')
        self.client.force_login(self.a.user)
        self.client.post(f, {'on': '0'})
        self.assertEqual(Follow.objects.count(), 0)

    def test_not_self_not_teacher(self):
        self.client.post(reverse('person_follow', args=[self.a.id]), {'on': '1'})
        self.assertEqual(self.client.get(reverse('person', args=[self.a.id])).status_code, 200)
        self.client.force_login(User.objects.create_user('t', password='p', is_staff=True))
        self.assertNotContains(self.client.get(self.url), 'Подписаться')
        self.client.post(reverse('person_follow', args=[self.b.id]), {'on': '1'})
        self.assertEqual(self.client.get(reverse('people') + '?cls=7B').context['found_n'], 2)
        self.assertEqual(Follow.objects.count(), 0)

    def test_search_blocked_guest(self):
        find = lambda q: self.client.get(reverse('people'), {'q': q}).context['found_n']
        self.assertEqual((find('әлиева'), find('артур КИМ'), find('zzz')), (1, 1, 0))
        self.c.user.is_active = False
        self.c.user.save()
        self.assertEqual(find('ким'), 0)
        self.assertEqual(self.client.get(reverse('person', args=[self.c.id])).status_code, 404)
        self.client.logout()
        SiteSettings.objects.update_or_create(pk=SiteSettings.get().pk, defaults={'guest_open': True})
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.get(reverse('people')).status_code, 302)

    def test_links(self):
        self.assertContains(self.client.get(reverse('workshop_game', args=[self.g.id])), reverse('person', args=[self.c.id]))
        self.assertContains(self.client.get(reverse('leaderboard')), self.url)
