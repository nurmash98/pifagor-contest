# -*- coding: utf-8 -*-
"""Game Generator: уроки, проверка, помощь, свои игры, доступ."""
import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from . import gamegen
from .gamegen.ggruntime import spec
from .models import GameGenWork, SiteSettings, Student, Teacher


class GameGenTests(TestCase):
    def setUp(self):
        s = SiteSettings.get(); s.new_design = 'all'; s.save()
        self.st = Student.objects.create(user=User.objects.create_user('kid', password='p'), full_name='Секретов Имя', school_class='7B')
        self.client.force_login(self.st.user)

    def post(self, url, body):
        return self.client.post(url, json.dumps(body), content_type='application/json')

    def solve(self, slug, pos, code=None, ok=True):
        s = gamegen.lessons()[slug]['steps'][pos - 1]
        res = [{'index': i, 'ok': ok, 'msg': ''} for i, c in enumerate(s['checks']) if spec.check_kind(c) == 'runtime']
        return self.post(reverse('gamegen_submit', args=[slug, pos]), {'code': s['solution'] if code is None else code, 'results': res}).json()

    def test_pages_open(self):
        self.assertContains(self.client.get(reverse('gamegen')), 'lesson-1-pygame.html')
        self.assertEqual(self.client.get(reverse('gamegen_plan', args=['lesson-1-pygame'])).status_code, 404)      # план — только учителю
        self.assertContains(self.client.get(reverse('gamegen')), 'Нарисуй круг')
        for slug in gamegen.lessons():
            self.assertEqual(self.client.get(reverse('gamegen_lesson', args=[slug, 1])).status_code, 200, slug)
        for key in list(gamegen.games())[::9]:
            self.assertEqual(self.client.get(reverse('gamegen_game', args=[key])).status_code, 200, key)
        self.assertEqual(self.client.get(reverse('gamegen_game', args=['nope-1'])).status_code, 404)
        self.assertContains(self.client.get(reverse('gamegen_runtime', args=['harness.py'])), 'def ')
        self.assertEqual(self.client.get(reverse('gamegen_runtime', args=['settings.py'])).status_code, 404)

    def test_every_solution_passes_server_checks(self):
        for slug, t in gamegen.lessons().items():
            for pos in range(1, len(t['steps']) + 1):
                self.assertTrue(self.solve(slug, pos)['passed'], (slug, pos))

    def test_server_does_not_trust_browser(self):
        d = self.solve('w1-circle', 1, code='print(1)')          # браузер «говорит», что всё хорошо, но круга в коде нет
        self.assertFalse(d['passed'])
        self.assertFalse(self.solve('w1-circle', 1, ok=False)['passed'])

    def test_steps_in_order_and_code_goes_on(self):
        self.assertEqual(self.client.get(reverse('gamegen_lesson', args=['first-window', 2])).status_code, 302)
        d = self.solve('first-window', 1)
        self.assertTrue(d['next_url'].endswith('/first-window/2/'))
        page = self.client.get(d['next_url']).context['page']
        self.assertTrue(page['code'])

    def test_help_after_tries(self):
        url = reverse('gamegen_help', args=['sg-ufo', 1])
        self.assertEqual(self.post(url, {'kind': 'full'}).status_code, 400)
        self.solve('sg-ufo', 1, code='a=1'); self.solve('sg-ufo', 1, code='a=1')
        self.assertEqual(GameGenWork.objects.get(key='sg-ufo:1').attempts, 1)          # один и тот же код — одна попытка
        self.solve('sg-ufo', 1, code='a=2'); self.solve('sg-ufo', 1, code='a=3')
        self.assertIn('code-blocks', self.post(url, {'kind': 'full'}).json()['html'])

    def test_save_and_my_games(self):
        save = reverse('gamegen_save')
        self.assertEqual(self.post(save + '?key=game:arcade-1', {'code': 'x=1'}).status_code, 200)
        self.assertEqual(self.client.get(reverse('gamegen_game', args=['arcade-1'])).context['page']['code'], 'x=1')
        for bad in ('game:zzz-1', 'my:чужая', 'w1-circle:9', 'first-window:3', ''):
            self.assertIn(self.post(save + '?key=' + bad, {'code': 'x'}).status_code, (400, 404), bad)
        self.assertEqual(self.post(save + '?key=game:arcade-1', {'code': 'x' * 70000}).status_code, 400)
        r = self.client.post(reverse('gamegen_new'), {'from': 'arcade-1'})
        w = GameGenWork.objects.get(key__startswith='my:')
        self.assertEqual((w.code, r.url), ('x=1', reverse('gamegen_my', args=[w.id])))
        other = Student.objects.create(user=User.objects.create_user('kid2', password='p'), full_name='Другой', school_class='8A')
        self.client.force_login(other.user)
        self.assertEqual(self.client.get(r.url).status_code, 404)
        self.assertEqual(self.post(save + '?key=' + w.key, {'code': 'hack'}).status_code, 400)
        self.assertEqual(self.client.get(reverse('gamegen_work', args=[w.id])).status_code, 404)

    def test_teacher_sees_only_own_classes(self):
        self.solve('w1-circle', 1)
        w = GameGenWork.objects.get()
        for name, classes, code in (('t1', '7B', 200), ('t2', '9C', 404)):
            u = User.objects.create_user(name, password='p', is_staff=True)
            Teacher.objects.create(user=u, classes=classes)
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse('gamegen_work', args=[w.id])).status_code, code)
            self.assertEqual('Секретов' in self.client.get(reverse('gamegen')).content.decode(), code == 200)

    def test_guest_looks_but_does_not_save(self):
        self.client.logout()
        r = self.client.get(reverse('gamegen_lesson', args=['w1-circle', 1]))
        self.assertEqual((r.status_code, r.context['page']['saveUrl'], r.context['page']['submitUrl']), (200, '', ''))
        self.assertEqual(self.post(reverse('gamegen_submit', args=['w1-circle', 1]), {'code': 'x'}).status_code, 302)
        self.assertEqual(self.client.post(reverse('gamegen_new')).status_code, 302)

    def test_closed_during_exam(self):
        from .middleware import EXAM_LOCKED_VIEWS
        for n in ('gamegen', 'gamegen_lesson', 'gamegen_game', 'gamegen_my', 'gamegen_save', 'gamegen_submit', 'gamegen_help', 'gamegen_new'):
            self.assertIn(n, EXAM_LOCKED_VIEWS)

    def test_lesson_plan_for_teacher(self):
        from pathlib import Path
        from django.contrib.auth.models import User
        from . import gamegen_views
        self.client.force_login(User.objects.create_user('planteacher', password='p', is_staff=True))
        r = self.client.get(reverse('gamegen_plan', args=['lesson-1-pygame']))
        self.assertContains(r, 'Начало урока')
        static = Path(__file__).parent / 'static'
        for f in [x['url'] for s in r.context['p']['stages'] for x in s['photos']] + [f'gamegen/pres/{n}' for n, _ in gamegen_views.PRES]:
            self.assertTrue((static / f).exists(), f)
