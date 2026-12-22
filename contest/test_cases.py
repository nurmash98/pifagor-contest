from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from . import banners, cases
from .models import CoinTransaction, LootCase, Student, Submission, Task


class KZ35CaseTests(TestCase):
    def setUp(self):
        # челлендж уже закончился (18.12) — в тестах продлеваем его и не показываем новогодний промо
        from unittest import mock
        from . import banners
        p = mock.patch.dict(banners.CHALLENGES['kz35'], {'ends': '2099-12-31 23:59:59'})
        p.start(); self.addCleanup(p.stop)
        q = mock.patch.dict(banners.CHALLENGES['ny27'], {'live': False})
        q.start(); self.addCleanup(q.stop)
        self.u = User.objects.create_user('s35', password='p')
        self.st = Student.objects.create(user=self.u, full_name='Ученик Кейс', school_class='7A')
        self.tasks = list(Task.objects.filter(tags__name='Тәуелсіздік 35'))

    def _solve(self, n):
        for t in self.tasks[:n]:
            Submission.objects.create(student=self.st, task=t, code='x', score=10, is_graded=True)

    def test_published_tasks_page_and_promo(self):
        self.assertEqual(len(self.tasks), 10)
        self.assertFalse(any(t.hidden for t in self.tasks))
        self.client.force_login(self.u)
        r = self.client.get(reverse('challenge', args=['kz35']))
        self.assertContains(r, 'kz35-banner-ru.webp')
        self.assertNotContains(r, 'Предпросмотр')
        from unittest import mock as m
        from datetime import date
        with m.patch('django.utils.timezone.localdate', return_value=date(2026, 12, 10)):
            self.assertContains(self.client.get(reverse('all_tasks')), '35 лет Независимости!')
        with mock.patch.dict(banners.CHALLENGES['kz35'], live=False):
            self.assertEqual(self.client.get(reverse('challenge', args=['kz35'])).status_code, 404)

    def test_pools_match_prices(self):
        leg = dict(cases.banner_pool('legend')); epi = dict(cases.banner_pool('epic'))
        self.assertTrue(leg and epi)
        self.assertNotIn('custom', leg)
        self.assertTrue(all(600 <= p <= 1500 for p in leg.values()))
        self.assertTrue(all(400 <= p < 600 for p in epi.values()))
        self.assertEqual(sum(p for _, p in cases.TABLE), 100)

    def test_case_flow(self):
        with mock.patch.dict(banners.CHALLENGES['kz35'], live=True):
            self._solve(6)
            self.assertEqual(banners.sync(self.st), [])
            self._solve(7)
            self.assertEqual(banners.sync(self.st), ['case:kz35'])
            self.assertEqual(banners.sync(self.st), [])          # один кейс
            self.client.force_login(self.u)
            self.assertContains(self.client.get(reverse('challenge', args=['kz35'])), 'kz-box')
            for rar in ['common', 'rare', 'epic', 'legend']:
                LootCase.objects.filter(student=self.st).update(opened_at=None, rarity='', prize_kind='', prize_key='', amount=0)
                CoinTransaction.objects.filter(student=self.st, kind='case').delete()
                with mock.patch('contest.cases.roll', return_value=rar):
                    r = self.client.post(reverse('challenge_case_open', args=['kz35'])).json()
                self.assertEqual(r['rarity'], rar)
                if rar in ('common', 'rare'):
                    lo, hi = (10, 49) if rar == 'common' else (50, 100)
                    self.assertTrue(lo <= r['amount'] <= hi)
                    self.assertEqual(CoinTransaction.objects.get(student=self.st, kind='case').amount, r['amount'])
                else:
                    self.st.refresh_from_db()
                    self.assertIn(r['key'], banners.owned(self.st))
            # повторное открытие — тот же результат
            again = self.client.post(reverse('challenge_case_open', args=['kz35'])).json()
            self.assertEqual(again['rarity'], 'legend')

    def test_jackpot_pick(self):
        with mock.patch.dict(banners.CHALLENGES['kz35'], live=True):
            self._solve(7); banners.sync(self.st)
            self.client.force_login(self.u)
            with mock.patch('contest.cases.roll', return_value='jackpot'):
                r = self.client.post(reverse('challenge_case_open', args=['kz35'])).json()
            self.assertEqual(r['kind'], 'pick')
            self.assertContains(self.client.get(reverse('challenge', args=['kz35'])), 'Тілек ағай')
            self.client.post(reverse('challenge_case_pick', args=['kz35']), {'avatar': 'tilek'})
            self.st.refresh_from_db()
            self.assertEqual(self.st.avatar, 'tilek')
            self.client.post(reverse('challenge_case_pick', args=['kz35']), {'avatar': 'ernar'})   # второй — нельзя
            self.st.refresh_from_db()
            self.assertNotIn('ernar', (self.st.owned_avatars or ''))

    def test_owned_banners_turn_into_coins(self):
        keys = [k for k, _ in cases.banner_pool('epic')]
        self.st.owned_banners = ','.join(keys); self.st.save()
        with mock.patch.dict(banners.CHALLENGES['kz35'], live=True):
            self._solve(7); banners.sync(self.st)
            with mock.patch('contest.cases.roll', return_value='epic'):
                c = cases.open_case(self.st)
        self.assertEqual(c.prize_kind, 'coins')
        self.assertTrue(400 <= c.amount < 600)
