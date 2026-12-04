import os
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from . import coins
from .models import CoinTransaction, Student, Submission, Task


class AIHintTests(TestCase):
    def setUp(self):
        cache.clear()
        u = User.objects.create_user('s', password='p')
        self.st = Student.objects.create(user=u, full_name='Айдана', school_class='7A')
        self.task = Task.objects.create(title='Сумма', level='A', description='Сложите a и b', input_example='2 3', output_example='5',
                                        test_cases=[{'input': '2 3', 'output': '5'}])
        self.client.force_login(u)
        self.url = reverse('task_ai_hint', args=[self.task.id])

    def fail_sub(self, code='a = input()\nprint(a)'):
        Submission.objects.update_or_create(student=self.st, task=self.task, defaults=dict(
            status='TODO', code=code, autotest_passed=0, autotest_total=1,
            autotest_results=[{'ok': False, 'input': '2 3', 'expected': '5', 'actual': '2 3'}]))

    def test_off_without_key(self):
        self.fail_sub()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('ANTHROPIC_API_KEY', None)
            self.assertEqual(self.client.post(self.url).json()['error'], 'off')
            self.assertNotContains(self.client.get(reverse('task_detail', args=[self.task.id])), 'ai-hint-btn')

    @mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test'})
    def test_first_free_then_one_coin_and_limits(self):
        self.assertEqual(self.client.post(self.url).json()['error'], 'nosub')
        self.fail_sub()
        self.assertContains(self.client.get(reverse('task_detail', args=[self.task.id])), 'бесплатно')
        answers = iter(['Проверь, что input() возвращает строку.', 'Числа в одной строке — используй split().'])
        def fake(task, st, code, fail, lang):
            return next(answers), None
        with mock.patch('contest.aihint_views.ai_hint', side_effect=fake):
            d = self.client.post(self.url).json()
            self.assertEqual(d['paid'], 'free'); self.assertIn('строку', d['text'])
            self.assertEqual(self.client.post(self.url).json()['error'], 'money')    # монет 0
            CoinTransaction.objects.create(student=self.st, key='grant:t', kind='grant', amount=3, at=__import__('django.utils.timezone', fromlist=['now']).now())
            d = self.client.post(self.url).json()
            self.assertEqual(d['paid'], 'coin'); self.assertEqual(coins.balance(self.st), 2)
        with mock.patch('contest.aihint_views.ai_hint', return_value=('тот же ответ', 'cached')):
            self.assertEqual(self.client.post(self.url).json()['paid'], 'none')        # тот же код — бесплатно
        with mock.patch('contest.aihint_views.ai_hint', return_value=(None, 'fail')):
            self.assertEqual(self.client.post(self.url).json()['error'], 'fail')
        self.assertEqual(coins.balance(self.st), 2)

    @mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test'})
    def test_hidden_olympiad_task_and_solved(self):
        self.fail_sub()
        Task.objects.filter(id=self.task.id).update(hidden=True)
        self.assertEqual(self.client.post(self.url).json()['error'], 'exam')
        Task.objects.filter(id=self.task.id).update(hidden=False)
        Submission.objects.filter(task=self.task).update(autotest_passed=1)
        self.assertEqual(self.client.post(self.url).json()['error'], 'solved')


class AIStatusTests(TestCase):
    def test_only_admin(self):
        u = User.objects.create_user('t', password='p')
        self.client.force_login(u)
        self.assertEqual(self.client.get('/teacher/ai-status/').status_code, 404)        # ученику нельзя
        a = User.objects.create_superuser('a', 'a@x.kz', 'p')
        self.client.force_login(a)
        with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}):
            self.assertContains(self.client.get('/teacher/ai-status/'), 'не видит')


class BilingualHintTests(TestCase):
    def test_one_request_gives_both_languages(self):
        import io, json
        from . import hints
        cache.clear()
        u = User.objects.create_user('b', password='p')
        st = Student.objects.create(user=u, full_name='Б', school_class='7A')
        task = Task.objects.create(title='T', level='A', description='d', test_cases=[{'input': '1', 'output': '1'}])
        calls = []
        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        def fake(req, timeout=0):
            calls.append(1)
            return Resp(json.dumps({'content': [{'type': 'text', 'text': '[RU]\nПроверь int().\n[KK]\nint() тексеріңіз.'}]}).encode())
        with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'k'}), mock.patch('contest.hints.urllib.request.urlopen', side_effect=fake):
            self.assertEqual(hints.ai_hint(task, st, 'print(1)', None, 'ru'), ('Проверь int().', None))
            self.assertEqual(hints.ai_hint(task, st, 'print(1)', None, 'kk'), ('int() тексеріңіз.', 'cached'))   # перевод без запроса
        self.assertEqual(len(calls), 1)
        self.assertEqual(hints._split_langs('просто текст'), {'ru': 'просто текст', 'kk': 'просто текст'})


class AIAnalyticsTests(TestCase):
    def test_calls_logged_and_page_shows_costs(self):
        import io, json
        from . import hints
        from .models import AiCall
        cache.clear()
        u = User.objects.create_user('c', password='p')
        st = Student.objects.create(user=u, full_name='Ученик Аналитика', school_class='7A')
        task = Task.objects.create(title='T', level='A', description='d', test_cases=[{'input': '1', 'output': '1'}])
        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        def fake(req, timeout=0):
            return Resp(json.dumps({'content': [{'type': 'text', 'text': '[RU]\nа\n[KK]\nә'}],
                                    'usage': {'input_tokens': 1000, 'output_tokens': 400}}).encode())
        with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}), mock.patch('contest.hints.urllib.request.urlopen', side_effect=fake):
            os.environ['ANTHROPIC_API_KEY'] = 'k'
            hints.ai_hint(task, st, 'print(1)', None, 'ru')
            hints.ai_hint(task, st, 'print(1)', None, 'kk')          # из кэша
            os.environ['ANTHROPIC_API_KEY'] = ''
            self.assertEqual(AiCall.objects.filter(cached=False).count(), 1)
            self.assertEqual(AiCall.objects.filter(cached=True).count(), 1)
            c = AiCall.objects.get(cached=False)
            self.assertEqual((c.input_tokens, c.output_tokens), (1000, 400))
            a = User.objects.create_superuser('a2', 'a@x.kz', 'p')
            self.client.force_login(a)
            page = self.client.get('/teacher/ai-status/').content.decode()
        self.assertIn('Какая модель дешевле', page)
        self.assertIn('Sonnet 5.5', page)
        self.assertIn('Ученик Аналитика', page)
        self.assertIn('$0.00030', page)          # 1000*0.10 + 400*0.50 за млн = $0.0003 (Haiku 5.5)
