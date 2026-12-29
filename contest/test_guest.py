# -*- coding: utf-8 -*-
"""Гость: просмотр без входа; ничего не отправляет, не видит имён учеников и закрытых задач."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import NoReverseMatch, get_resolver, reverse
from django.utils import timezone

from .models import CoinTransaction, Course, SiteSettings, Student, Submission, Tag, Task, Topic, WorkshopGame


class GuestTests(TestCase):
    def setUp(self):
        self.st = Student.objects.create(user=User.objects.create_user('kid', password='p'), full_name='Тайнаев Секрет', school_class='7B')
        self.task = Task.objects.create(title='Открытая задача', level='A', description='x', input_example='1', output_example='1')
        self.bank = Task.objects.create(title='Банк СОР', level='A', description='x', input_example='1', output_example='1', hidden=True, exam_only=True)
        tag = Tag.objects.create(name='тег-банка')
        self.bank.tags.add(tag)
        Submission.objects.create(student=self.st, task=self.task, status='DONE', score=10, is_graded=True, last_submitted_at=timezone.now())
        self.course = Course.objects.create(name='Для всех', is_visible=True)
        self.closed = Course.objects.create(name='Только 9A', is_visible=True, visible_classes='9A')
        self.hidden = Course.objects.create(name='Скрытый', is_visible=False)
        self.topic = Topic.objects.create(course=self.course, name='т', theory_html='<p>теория</p>')
        self.topic.tasks.add(self.task)
        self.game = WorkshopGame.objects.create(author=self.st, title='Змейка', html='<b>game</b>', status='published', published_at=timezone.now())
        self.draft = WorkshopGame.objects.create(author=self.st, title='Черновик', html='x', status='pending')

    def mode(self, design='off', guest=True):
        s = SiteSettings.get()
        s.new_design, s.guest_open = design, guest
        s.save()

    def open_pages(self):
        return ['/', reverse('all_tasks'), reverse('task_detail', args=[self.task.id]), reverse('courses'), reverse('course_detail', args=[self.course.id]),
                reverse('topic_theory', args=[self.topic.id]), reverse('shop'), reverse('workshop'), reverse('workshop_game', args=[self.game.id]),
                reverse('workshop_frame', args=[self.game.id])]

    def test_view_only_without_names(self):
        for design in ('off', 'all'):
            self.mode(design)
            for url in self.open_pages():
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200, (design, url))
                h = r.content.decode()
                self.assertNotIn('Тайнаев', h, url)
                self.assertNotIn('Банк СОР', h, url)
                self.assertNotIn('тег-банка', h, url)

    def test_closed_things(self):
        self.mode('all')
        self.assertEqual(self.client.get(reverse('task_detail', args=[self.bank.id])).status_code, 404)
        for c in (self.closed, self.hidden):
            self.assertEqual(self.client.get(reverse('course_detail', args=[c.id])).status_code, 302)
        self.assertNotIn('Только 9A', self.client.get(reverse('courses')).content.decode())
        self.assertEqual(self.client.get(reverse('workshop_game', args=[self.draft.id])).status_code, 404)

    def test_nothing_can_be_sent(self):
        self.mode('all')
        subs, tx = Submission.objects.count(), CoinTransaction.objects.count()
        for url in self.open_pages() + [reverse('daily_gift'), reverse('shop_buy'), reverse('wall_set'), reverse('task_draft', args=[self.task.id]),
                                        reverse('workshop_like', args=[self.game.id]), reverse('workshop_played', args=[self.game.id])]:
            r = self.client.post(url, {'code': 'print(1)', 'wall': '4', 'banner': 'ocean'})
            self.assertEqual(r.status_code, 302, url)
            self.assertIn('/login/', r.url)
        self.assertEqual((subs, tx), (Submission.objects.count(), CoinTransaction.objects.count()))

    def test_other_pages_ask_login_and_no_names_anywhere(self):
        self.mode('all')
        for name in ('leaderboard', 'exam_list', 'news_list', 'profile', 'hall_of_fame', 'student_list', 'codegames'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)
        for name in {k for k in get_resolver().reverse_dict if isinstance(k, str)}:
            try:
                url = reverse(name)
            except NoReverseMatch:
                continue
            r = self.client.get(url)
            self.assertLess(r.status_code, 500, name)
            if r.status_code == 200 and not r.streaming:
                self.assertNotIn('Тайнаев', r.content.decode(errors='ignore'), name)

    def test_switch_off(self):
        self.mode('all', guest=False)
        for url in self.open_pages():
            self.assertEqual(self.client.get(url).status_code, 302, url)
        self.assertNotIn('Посмотреть как гость', self.client.get(reverse('login')).content.decode())

    def test_login_from_guest_returns_to_task(self):
        self.mode()
        url = reverse('task_detail', args=[self.task.id])
        self.assertIn(f'/login/?next={url}', self.client.get(url).content.decode())
        self.assertEqual(self.client.post(f'/login/?next={url}', {'username': 'kid', 'password': 'p'}).url, url)

    def test_startups_open_without_names(self):
        from .models import Startup
        st = Student.objects.create(user=User.objects.create_user('team1', password='p'), full_name='Секретов Имя', school_class='9A')
        pub = Startup.objects.create(title='ЭкоКапля', author=st, status='published', description='Вода', presentation_url='https://slides.example/x', pdf=b'%PDF-1')
        draft = Startup.objects.create(title='Черновик', author=st, status='draft')
        for r in (self.client.get(reverse('startups')), self.client.get(reverse('startup_detail', args=[pub.id]))):
            self.assertContains(r, 'ЭкоКапля')
            self.assertNotContains(r, 'Секретов')
            self.assertNotContains(r, 'slides.example')
            self.assertNotContains(r, 'Черновик')
        self.assertEqual(self.client.get(reverse('startup_detail', args=[draft.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse('startup_pdf', args=[pub.id])).status_code, 302)
        self.assertEqual(self.client.post(reverse('startup_rate', args=[pub.id]), {'stars': 5}).status_code, 302)
        self.assertEqual(self.client.get(reverse('startup_new')).status_code, 302)
