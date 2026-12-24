from datetime import datetime
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import advent, avatars, banners, coins
from .models import LootCase, Student, Submission, Teacher


def at(day, month=12, year=2026, hour=10):
    return timezone.make_aware(datetime(year, month, day, hour))


class AdventTests(TestCase):
    def setUp(self):
        self.st = Student.objects.create(user=User.objects.create_user('adv1', password='p'), full_name='Ученик Снежков', school_class='7B')
        self.tasks = advent.tasks()

    def solve(self, day):
        Submission.objects.update_or_create(student=self.st, task=self.tasks[day], defaults=dict(score=10, is_graded=True))

    def test_tasks_hidden_and_mapped(self):
        self.assertEqual(sorted(self.tasks), list(range(24, 32)))
        self.assertTrue(all(t.hidden for t in self.tasks.values()))
        for t in self.tasks.values():
            self.assertEqual(t.test_cases[0]['output'], t.output_example)

    def test_task_gate_by_day(self):
        self.client.force_login(self.st.user)
        url = reverse('task_detail', args=[self.tasks[27].id])
        with mock.patch('django.utils.timezone.now', return_value=at(25)):
            r = self.client.get(url)
            self.assertRedirects(r, reverse('advent'), fetch_redirect_response=False)
        with mock.patch('django.utils.timezone.now', return_value=at(27)):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_claim_flow(self):
        self.client.force_login(self.st.user)
        with mock.patch('django.utils.timezone.now', return_value=at(31, hour=12)):
            r = self.client.post(reverse('advent_claim'), {'day': '24'})
            self.assertEqual(r.status_code, 400)                       # не решена
            self.solve(24)
            r = self.client.post(reverse('advent_claim'), {'day': '24'}).json()
            self.assertTrue(r['ok'])
            self.assertEqual(r['prizes'][0]['amount'], 30)
            bal = coins.balance(self.st)
            self.assertEqual(self.client.post(reverse('advent_claim'), {'day': '24'}).status_code, 400)  # второй раз нельзя
            self.assertEqual(coins.balance(self.st), bal)
            self.solve(31)
            r = self.client.post(reverse('advent_claim'), {'day': '31'}).json()
            self.assertEqual([p['kind'] for p in r['prizes']], ['avatar', 'banner', 'coins'])
            self.st.refresh_from_db()
            self.assertIn('ny_panda', avatars.owned(self.st))
            self.assertIn('ny_night', banners.owned(self.st))
            page = self.client.get(reverse('advent'))
            self.assertContains(page, 'Аяз Ата')
            self.assertContains(page, 'ny-panda.webp')
        self.assertEqual(set(LootCase.objects.filter(student=self.st).values_list('key', flat=True)), {'adv27-24', 'adv27-31'})

    def test_future_window_cannot_be_claimed(self):
        self.solve(30)
        with mock.patch('django.utils.timezone.now', return_value=at(29)):
            self.assertIsNone(advent.claim(self.st, 30))
        with mock.patch('django.utils.timezone.now', return_value=at(8, 1, 2027)):
            self.assertIsNone(advent.claim(self.st, 30))               # календарь закрыт

    def test_page_locked_hides_tasks_and_teacher_view(self):
        self.client.force_login(self.st.user)
        with mock.patch('django.utils.timezone.now', return_value=at(24)):
            r = self.client.get(reverse('advent'))
            self.assertContains(r, self.tasks[24].title)
            self.assertNotContains(r, self.tasks[25].title)
        tu = User.objects.create_user('advt', password='p', is_staff=True)
        Teacher.objects.create(user=tu, full_name='Учитель', classes='7B')
        self.client.force_login(tu)
        with mock.patch('django.utils.timezone.now', return_value=at(24)):
            r = self.client.get(reverse('advent'))
            self.assertContains(r, self.tasks[31].title)
            self.assertContains(r, 'ny-cat.webp')

    def test_shop_shows_advent_items(self):
        self.client.force_login(self.st.user)
        r = self.client.get(reverse('shop'))
        self.assertContains(r, 'b-ny_garland')
        self.assertContains(r, reverse('advent'))
        self.assertEqual(self.client.post(reverse('shop_buy'), {'avatar': 'ny_cat'}).status_code, 302)
        self.st.refresh_from_db()
        self.assertNotIn('ny_cat', avatars.owned(self.st))
