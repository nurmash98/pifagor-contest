from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from . import exam_views
from .models import Student, Tag, Task, Teacher


class SorBankTests(TestCase):
    def setUp(self):
        self.tag = Tag.objects.get(name='СОР/СОЧ: цикл FOR')
        self.bank = Task.objects.filter(tags=self.tag)
        tu = User.objects.create_user('t_bank', password='p', is_staff=True)
        Teacher.objects.create(user=tu, full_name='Учитель', classes='7A')
        su = User.objects.create_user('s_bank', password='p')
        Student.objects.create(user=su, full_name='Ученик Банк', school_class='7A')
        self.tu, self.su = tu, su

    def test_bank_loaded_hidden(self):
        self.assertEqual(self.bank.filter(level='A').count(), 40)
        self.assertEqual(self.bank.filter(level='B').count(), 20)
        self.assertFalse(self.bank.filter(hidden=False).exists())
        self.assertFalse(self.bank.filter(exam_only=False).exists())
        self.assertTrue(all(t.test_cases and t.description_kk and t.title_kk for t in self.bank))

    def test_students_dont_see_it(self):
        t = self.bank.first()
        self.client.force_login(self.su)
        self.assertNotContains(self.client.get(reverse('all_tasks')), t.title)
        r = self.client.get(reverse('task_detail', args=[t.id]))
        self.assertEqual(r.status_code, 302)
        self.assertNotIn(self.tag, Tag.visible())

    def test_teacher_can_pick_for_sor(self):
        t = self.bank.first()
        self.client.force_login(self.tu)
        r = self.client.get(reverse('exam_create'))
        self.assertContains(r, t.title)
        self.assertContains(r, '🔒 СОР/СОЧ')
        self.assertContains(r, 'СОР/СОЧ: цикл FOR')
        ids = exam_views._slot_candidates({'tag': self.tag.id, 'level': 'A'})
        self.assertEqual(len(ids), 40)

    def test_teacher_reads_bank_in_catalog(self):
        t = self.bank.first()
        self.client.force_login(self.tu)
        r = self.client.get(reverse('all_tasks') + f'?tag={self.tag.id}')
        self.assertContains(r, '🔒 СОР/СОЧ')
        self.assertContains(r, t.title)
        self.assertContains(self.client.get(reverse('task_detail', args=[t.id])), t.title)
