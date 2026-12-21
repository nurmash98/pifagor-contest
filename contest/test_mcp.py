import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Attempt, Exam, McpToken, Student, Submission, Task, Teacher


class McpTests(TestCase):
    def setUp(self):
        self.tu = User.objects.create_user('tm', password='p', is_staff=True)
        Teacher.objects.create(user=self.tu, full_name='Учитель', classes='7B')
        mk = lambda u, n, c: Student.objects.create(user=User.objects.create_user(u, password='p'), full_name=n, school_class=c)
        self.s = mk('m1', 'Еньков Василий', '7B')
        self.other = mk('m2', 'Чужой Ученик', '9A')
        self.task = Task.objects.create(title='Сумма', level='A', test_cases=[{'input': '', 'output': '1'}])
        sub = Submission.objects.create(student=self.s, task=self.task, score=10, is_graded=True)
        now = timezone.now()
        for i in range(3):
            Attempt.objects.create(submission=sub, number=i + 1, code='a=int(input())\nprint(a*a+a*2+1)\n' * 3,
                                   submitted_at=now, score=10, key_count=2)
        Exam.objects.create(kind='SOR', title='СОР (2 четверть)', school_class='7B', start_at=now, duration_minutes=40)
        self.client.force_login(self.tu)
        self.client.post(reverse('mcp_settings'), {'action': 'create'})
        self.url = '/mcp/%s/' % McpToken.objects.get(user=self.tu).key
        self.client.logout()

    def rpc(self, method, params=None, i=1):
        r = self.client.post(self.url, json.dumps({'jsonrpc': '2.0', 'id': i, 'method': method, 'params': params or {}}),
                             content_type='application/json')
        return r.json()

    def call(self, tool, **args):
        res = self.rpc('tools/call', {'name': tool, 'arguments': args})['result']
        return res, json.loads(res['content'][0]['text']) if not res['isError'] else None

    def test_protocol(self):
        init = self.rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't'}})
        self.assertEqual(init['result']['protocolVersion'], '2025-06-18')
        r = self.client.post(self.url, json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}), content_type='application/json')
        self.assertEqual(r.status_code, 202)
        names = [t['name'] for t in self.rpc('tools/list')['result']['tools']]
        self.assertIn('cheating_check', names)
        self.assertEqual(self.client.post('/mcp/wrong/', '{}', content_type='application/json').status_code, 404)

    def test_tools_scoped_to_teacher(self):
        _, d = self.call('list_classes')
        self.assertEqual([c['class'] for c in d['classes']], ['7B'])
        _, d = self.call('find_students', name='Еньков')
        self.assertEqual(d['students'][0]['id'], self.s.id)
        res, _ = self.call('student_activity', student_id=self.other.id)
        self.assertTrue(res['isError'])
        _, d = self.call('student_submissions', student_id=self.s.id, limit=2)
        self.assertTrue(d['submissions'][0]['looks_pasted'])
        _, d = self.call('cheating_check', school_class='7B')
        self.assertEqual(d['students'][0]['name'], 'Еньков Василий')
        for name, args in [('search_tasks', {'query': 'Сумма'}), ('get_task', {'task_id': self.task.id}), ('task_stats', {'min_tried': 1}),
                           ('list_exams', {}), ]:
            res, d = self.call(name, **args)
            self.assertFalse(res['isError'], name)
        exam_id = Exam.objects.get().id
        for name in ('exam_results', 'exam_prep'):
            res, _ = self.call(name, exam_id=exam_id)
            self.assertFalse(res['isError'], name)

    def test_off(self):
        self.client.force_login(self.tu)
        self.client.post(reverse('mcp_settings'), {'action': 'off'})
        self.client.logout()
        self.assertEqual(self.client.post(self.url, '{}', content_type='application/json').status_code, 404)
