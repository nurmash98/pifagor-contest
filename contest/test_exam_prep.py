from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Attempt, Exam, Student, Submission, Tag, Task, Teacher


class ExamPrepTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.for_tag = Tag.objects.create(name='for_prep')
        other = Tag.objects.create(name='other_prep')
        self.t1 = Task.objects.create(title='Цикл 1', level='A', test_cases=[{'input': '', 'output': '1'}])
        self.t1.tags.add(self.for_tag)
        self.t2 = Task.objects.create(title='Другое', level='A', test_cases=[{'input': '', 'output': '1'}])
        self.t2.tags.add(other)
        mk = lambda u, n: Student.objects.create(user=User.objects.create_user(u, password='p'), full_name=n, school_class='7A')
        self.a, self.b, self.c = mk('pa', 'Айгуль'), mk('pb', 'Бекзат'), mk('pc', 'Вика')
        tu = User.objects.create_user('tp', password='p', is_staff=True)
        Teacher.objects.create(user=tu, full_name='Учитель', classes='7A')
        self.tu = tu
        self.exam = Exam.objects.create(kind='SOR', title='СОР (2 четверть)', school_class='7A',
                                        start_at=now + timedelta(days=1), duration_minutes=40)
        self.exam.tasks.add(self.t1)

        def tries(st, task, days_ago, n=1, score=10):
            sub, _ = Submission.objects.get_or_create(student=st, task=task)
            for i in range(n):
                Attempt.objects.create(submission=sub, number=sub.attempts.count() + 1,
                                       submitted_at=now - timedelta(days=days_ago, minutes=i), score=score)
        tries(self.a, self.t1, 1, 2)          # по теме, два разных дня → готовится
        tries(self.a, self.t1, 3, 2)
        tries(self.b, self.t2, 2, 1)          # не по теме → немного
        tries(self.c, self.t1, 10, 5)         # только раньше окна → не готовится, активность упала

    def test_analysis_and_pages(self):
        from .exam_prep import analyse
        a = analyse(self.exam, 7)
        states = {r['student'].full_name: r['state'] for r in a['rows']}
        self.assertEqual(states, {'Айгуль': 'ready', 'Бекзат': 'some', 'Вика': 'none'})
        vika = next(r for r in a['rows'] if r['student'] == self.c)
        self.assertEqual((vika['base'], vika['win'], vika['trend']), (5, 0, 'down'))
        self.assertEqual([t.name for t in a['tags']], ['for_prep'])
        self.client.force_login(self.tu)
        r = self.client.get(reverse('exam_prep_list'))
        self.assertContains(r, 'СОР (2 четверть)')
        r = self.client.get(reverse('exam_prep_detail', args=[self.exam.id]) + '?days=3')
        self.assertContains(r, 'Айгуль')
        self.assertContains(r, 'готовится')
        self.client.force_login(self.a.user)
        self.assertNotEqual(self.client.get(reverse('exam_prep_detail', args=[self.exam.id])).status_code, 200)

    def test_after_exam_shows_grades_column(self):
        self.exam.start_at = timezone.now() - timedelta(hours=1)
        self.exam.save()
        self.client.force_login(self.tu)
        r = self.client.get(reverse('exam_prep_detail', args=[self.exam.id]))
        self.assertContains(r, 'Оценка')
        self.assertContains(self.client.get(reverse('exam_prep_list')), 'прошёл')

    def test_short_windows(self):
        from .exam_prep import analyse
        self.exam.start_at = timezone.now() - timedelta(hours=12)
        self.exam.save()
        a = analyse(self.exam, 1)
        states = {r['student'].full_name: r['state'] for r in a['rows']}
        self.assertEqual(states['Айгуль'], 'ready')        # 2 отправки по теме за 1 день
        self.assertEqual(states['Бекзат'], 'none')
        self.client.force_login(self.tu)
        r = self.client.get(reverse('exam_prep_detail', args=[self.exam.id]) + '?days=2')
        self.assertContains(r, '2 дн.')
