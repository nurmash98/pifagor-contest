from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import LootCase, Student, Submission, Task, Teacher


class NewYearChallengeTests(TestCase):
    def setUp(self):
        self.st = Student.objects.create(user=User.objects.create_user('ny1', password='p'), full_name='Ученик Ёлкин', school_class='7B')
        self.tasks = list(Task.objects.filter(tags__name='Жаңа жыл 2027').order_by('id'))

    def solve(self, k):
        for t in self.tasks[:k]:
            Submission.objects.update_or_create(student=self.st, task=t, defaults=dict(score=10, is_graded=True))

    def test_tasks_and_milestones(self):
        self.assertEqual(len(self.tasks), 15)
        self.assertEqual(sorted({t.level for t in self.tasks}), ['A', 'B', 'C'])
        self.client.force_login(self.st.user)
        self.solve(4)
        r = self.client.get(reverse('challenge', args=['ny27']))
        self.assertContains(r, 'Аяз Ата')
        self.assertFalse(LootCase.objects.filter(student=self.st).exists())
        self.solve(10)
        self.client.get(reverse('challenge', args=['ny27']))
        self.assertEqual(sorted(LootCase.objects.filter(student=self.st).values_list('key', flat=True)), ['ny27-1', 'ny27-2'])
        r = self.client.post(reverse('challenge_case_open', args=['ny27']), {'n': '2'}).json()
        self.assertTrue(r['ok'])
        self.assertIsNotNone(LootCase.objects.get(student=self.st, key='ny27-2').opened_at)
        self.assertIsNone(LootCase.objects.get(student=self.st, key='ny27-1').opened_at)
        self.assertEqual(self.client.post(reverse('challenge_case_open', args=['ny27']), {'n': '3'}).status_code, 400)
        self.solve(15)
        self.client.get(reverse('challenge', args=['ny27']))
        self.assertTrue(LootCase.objects.filter(student=self.st, key='ny27-3').exists())

    def test_tasks_pass_reference(self):
        """Тесты задач согласованы с примерами."""
        for t in self.tasks:
            self.assertEqual(t.test_cases[0]['output'], t.output_example)
            self.assertTrue(t.description_kk and t.title_kk)

    def test_teacher_sees_page_and_site_decor(self):
        tu = User.objects.create_user('nyt', password='p', is_staff=True)
        Teacher.objects.create(user=tu, full_name='Учитель', classes='7B')
        self.client.force_login(tu)
        r = self.client.get(reverse('challenge', args=['ny27']))
        self.assertContains(r, 'Подарки учеников')
