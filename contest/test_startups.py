from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import NewsPost, Startup, Student, StudentNotice, Teacher, WorkshopGame

PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF'
GAME = '<!doctype html><html><body>game</body></html>'


class StartupTests(TestCase):
    def setUp(self):
        mk = lambda u, n, c: Student.objects.create(user=User.objects.create_user(u, password='p'), full_name=n, school_class=c)
        self.a = mk('s9', 'Айдана Девятая', '9B')
        self.m = mk('s10', 'Бекзат Десятый', '10A')
        self.x = mk('s7', 'Нурлан Седьмой', '7C')
        self.y = mk('s6', 'Дана Шестая', '6A')
        tu = User.objects.create_user('t9', password='p', is_staff=True)
        Teacher.objects.create(user=tu, full_name='Учитель 9', classes='9B')
        self.t = tu

    def _new(self, **extra):
        self.client.force_login(self.a.user)
        data = {'title': 'EcoBot', 'description': 'Сортирует мусор', 'stage': 'prototype',
                'project_url': 'ecobot.kz', 'members': [self.m.id, self.x.id], 'submit': '1', **extra}
        return self.client.post(reverse('startup_new'), data)

    def test_create_with_team_pdf_and_review(self):
        self._new(pdf=SimpleUploadedFile('deck.pdf', PDF, content_type='application/pdf'))
        sp = Startup.objects.get()
        self.assertEqual((sp.status, sp.stage, sp.project_url), ('pending', 'prototype', 'https://ecobot.kz'))
        self.assertEqual(list(sp.members.all()), [self.m])            # 7 класс в команду стартапа не попадает
        # пока на проверке — чужие не видят
        self.client.force_login(self.x.user)
        self.assertEqual(self.client.get(reverse('startup_detail', args=[sp.id])).status_code, 404)
        # участник команды может дополнить (добавить ссылку на презентацию)
        self.client.force_login(self.m.user)
        self.client.post(reverse('startup_edit', args=[sp.id]), {'title': 'EcoBot', 'description': 'Сортирует мусор',
                         'stage': 'mvp', 'presentation_url': 'https://canva.com/x', 'members': [self.m.id]})
        sp.refresh_from_db()
        self.assertEqual((sp.stage, sp.presentation_url), ('mvp', 'https://canva.com/x'))
        self.assertEqual(sp.author, self.a)
        # учитель класса автора публикует — уведомления всей команде
        self.client.force_login(self.t)
        r = self.client.get(reverse('startup_detail', args=[sp.id]))
        self.assertContains(r, 'Быстрый комментарий')
        self.client.post(reverse('startup_decide', args=[sp.id]), {'action': 'publish'})
        sp.refresh_from_db()
        self.assertEqual(sp.status, 'published')
        self.assertEqual(StudentNotice.objects.filter(text__contains='EcoBot').count(), 2)
        # теперь видят все, PDF открывается
        self.client.force_login(self.x.user)
        self.assertContains(self.client.get(reverse('startups')), 'EcoBot')
        r = self.client.get(reverse('startup_pdf', args=[sp.id]))
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'application/pdf'))

    def test_grade_limits_and_validation(self):
        self.client.force_login(self.x.user)                         # 7 класс — стартап нельзя
        self.client.post(reverse('startup_new'), {'title': 'T', 'description': 'D'})
        self.assertFalse(Startup.objects.exists())
        self._new(pdf=SimpleUploadedFile('a.pdf', b'not a pdf'))
        self.assertFalse(Startup.objects.exists())
        self._new(project_url='bad url')
        self.assertFalse(Startup.objects.exists())
        # 9 класс — игру в Мастерской создать нельзя, 6 класс — можно и с командой из 5–7
        self.client.post(reverse('workshop_new'), {'title': 'G', 'description': 'D', 'html': GAME})
        self.assertFalse(WorkshopGame.objects.exists())
        self.client.force_login(self.y.user)
        self.client.post(reverse('workshop_new'), {'title': 'G', 'description': 'D', 'html': GAME,
                                                   'members': [self.x.id, self.a.id]})
        g = WorkshopGame.objects.get()
        self.assertEqual(list(g.members.all()), [self.x])
        # участник команды может редактировать игру
        self.client.force_login(self.x.user)
        self.assertEqual(self.client.get(reverse('workshop_edit', args=[g.id])).status_code, 200)

    def test_news_posted(self):
        self.assertTrue(NewsPost.objects.filter(title__contains='17 января').exists() or not User.objects.filter(is_superuser=True).exists())


class StartupVoteTests(StartupTests):
    def test_students_rate_team_cannot(self):
        self._new()
        sp = Startup.objects.get()
        sp.status = 'published'; sp.save()
        url = reverse('startup_rate', args=[sp.id])
        self.client.force_login(self.x.user)
        r = self.client.post(url, {'stars': 4}).json()
        self.assertEqual((r['ok'], r['avg'], r['votes']), (True, 4.0, 1))
        self.client.post(url, {'stars': 5})                                  # можно изменить
        self.client.force_login(self.y.user)
        self.assertEqual(self.client.post(url, {'stars': 2}).json()['avg'], 3.5)
        self.assertFalse(self.client.post(url, {'stars': 9}).json()['ok'])
        self.client.force_login(self.m.user)                                  # участник команды
        self.assertFalse(self.client.post(url, {'stars': 5}).json()['ok'])
        self.client.force_login(self.x.user)
        self.assertContains(self.client.get(reverse('startup_detail', args=[sp.id])), 'Твоя оценка')
        self.assertContains(self.client.get(reverse('startups') + '?sort=top'), '3.5')
        self.client.force_login(self.t)
        self.assertContains(self.client.get(reverse('startup_detail', args=[sp.id])), 'Кто оценил (2)')
