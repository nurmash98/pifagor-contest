# -*- coding: utf-8 -*-
"""Окна рабочего стола: шапка раздела, данные для окна, прогресс курса."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from . import home
from .models import Course, SiteSettings, Student, Submission, Task, Topic


class WindowTests(TestCase):
    def setUp(self):
        s = SiteSettings.get(); s.new_design = 'all'; s.save()
        self.st = Student.objects.create(user=User.objects.create_user('kid', password='p'), full_name='А Б', school_class='7B')
        self.client.force_login(self.st.user)

    def test_every_page_knows_its_app(self):
        u = self.st.user
        self.assertIsNone(home.current('/', u, 'ru'))
        for path, title in (('/shop/', 'Магазин'), ('/task/5/', 'Задачи'), ('/exams/3/', 'СОР и СОЧ'), ('/teacher/students/', 'Ученики'),
                            ('/teacher/courses/create/', 'Кабинет'), ('/courses/8/', 'Курсы')):
            self.assertEqual(home.current(path, u, 'ru')['title'], title)
        self.assertEqual(home.current('/none/', u, 'ru')['icon'], 'window')

    def test_page_can_live_in_window(self):
        r = self.client.get(reverse('shop'))
        self.assertEqual(r['X-Frame-Options'], 'SAMEORIGIN')
        self.assertContains(r, 'class="os-tb"')
        self.assertContains(r, f'data-uid="{self.st.user_id}"')
        self.assertNotContains(self.client.get('/'), 'class="os-tb"')
        self.assertNotContains(self.client.get('/'), '<details class="more">')

    def test_old_design_untouched(self):
        s = SiteSettings.get(); s.new_design = 'off'; s.save()
        for n in ('shop', 'courses', 'profile'):
            r = self.client.get(reverse(n))
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, 'os-tb'); self.assertNotContains(r, 'o-tabs')

    def test_course_progress(self):
        c = Course.objects.create(name='К', is_visible=True)
        t = Topic.objects.create(course=c, name='т')
        a, b, h = (Task.objects.create(title=x, level='A', description='x', hidden=x == 'h') for x in 'abh')
        t.tasks.add(a, b, h)
        Submission.objects.create(student=self.st, task=a, status='DONE', score=10, is_graded=True)
        course = self.client.get(reverse('courses')).context['courses'][0]
        self.assertEqual((course.n_done, course.n_tasks, course.pct), (1, 2, 50))

    def test_exam_started_in_window_leaves_it(self):
        """СОР, начатый в окне, уходит из окна на полноэкранную страницу."""
        from pathlib import Path
        t = (Path(__file__).parent / 'templates' / 'exam_frame_mark.html').read_text()
        self.assertIn('oswin-', t)
        self.assertIn('window.top.location.replace', t)

    def test_banner_in_menu_and_profile(self):
        for banner, cls in (('galaxy', 'os-hd nb b-galaxy'), ('custom', 'os-hd nb b-custom fx-'), ('', 'os-hd plain')):
            self.st.name_banner = banner
            self.st.custom_banner = {'c1': '#112233', 'c2': '#445566', 'fx': 'shine', 'icon': '🚀'} if banner == 'custom' else {}
            self.st.save()
            home = self.client.get('/')
            self.assertContains(home, cls, count=1)
            self.assertEqual('class="cheer bnr nb b-' in home.content.decode(), bool(banner))      # баннер под приветствием
            self.assertContains(self.client.get(reverse('profile')), cls, count=2)

    def test_shop_price_only_once(self):
        r = self.client.get(reverse('shop'))
        self.assertNotContains(r, 'Купить ·')
        self.assertTrue(r.context['avatars'][0]['owned'])            # обычный аватар не продаётся
