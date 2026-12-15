from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import CoinTransaction, Student, StudentNotice, WorkshopGame, WorkshopPlay

GAME = '<!doctype html><html><body><h1>Игра</h1><script>document.title="x"</script></body></html>'


class WorkshopTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('adm', 'a@x.kz', 'p')
        self.ua = User.objects.create_user('auth', password='p')
        self.author = Student.objects.create(user=self.ua, full_name='Автор Игры', school_class='6B')
        self.up = User.objects.create_user('pl', password='p')
        self.player = Student.objects.create(user=self.up, full_name='Игрок Один', school_class='7A')

    def _create(self, submit=True):
        self.client.force_login(self.ua)
        data = {'title': 'Циклы', 'description': 'Учит for', 'subject': 'Информатика', 'grade': '7', 'html': GAME}
        if submit:
            data['submit'] = '1'
        self.client.post(reverse('workshop_new'), data)
        return WorkshopGame.objects.get()

    def test_full_flow_publish_play_rate_coins(self):
        g = self._create()
        self.assertEqual(g.status, 'pending')
        # до публикации другие не видят
        self.client.force_login(self.up)
        self.assertEqual(self.client.get(reverse('workshop_game', args=[g.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse('workshop_frame', args=[g.id])).status_code, 404)
        # учитель чужого класса игру не видит; учитель класса автора — видит и может проверять
        from .models import Teacher
        t = User.objects.create_user('t', password='p', is_staff=True)
        Teacher.objects.create(user=t, full_name='Чужой', classes='7A')
        self.client.force_login(t)
        self.assertNotContains(self.client.get(reverse('workshop_review')), 'Циклы')
        self.assertEqual(self.client.get(reverse('workshop_game', args=[g.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'publish'}).status_code, 404)
        t8 = User.objects.create_user('t8', password='p', is_staff=True)
        Teacher.objects.create(user=t8, full_name='Свой', classes='6B')
        self.client.force_login(t8)
        self.assertContains(self.client.get(reverse('workshop_review')), 'Циклы')
        self.assertContains(self.client.get(reverse('workshop_game', args=[g.id])), 'Проверка (учитель)')
        # админ публикует
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('workshop_review')), 'Циклы')
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'publish', 'c_learn': 'on'})
        g.refresh_from_db()
        self.assertEqual(g.status, 'published')
        self.assertEqual(CoinTransaction.objects.get(student=self.author, key=f'ws:pub:{g.id}').amount, 20)
        self.assertTrue(StudentNotice.objects.filter(student=self.author).exists())
        # игрок: фрейм в песочнице
        self.client.force_login(self.up)
        r = self.client.get(reverse('workshop_frame', args=[g.id]))
        self.assertIn('sandbox allow-scripts', r['Content-Security-Policy'])
        self.assertNotIn('allow-same-origin', r['Content-Security-Policy'])
        self.assertIn("connect-src 'none'", r['Content-Security-Policy'])
        # оценить до игры нельзя
        self.assertEqual(self.client.post(reverse('workshop_rate', args=[g.id]), {'stars': 5}).status_code, 400)
        self.client.post(reverse('workshop_played', args=[g.id]))
        self.client.post(reverse('workshop_played', args=[g.id]))          # повторно монет не даёт
        self.assertEqual(CoinTransaction.objects.filter(student=self.author, kind='workshop').count(), 2)
        self.assertEqual(self.client.post(reverse('workshop_rate', args=[g.id]), {'stars': 4}).json()['avg'], 4.0)
        self.assertEqual(self.client.post(reverse('workshop_rate', args=[g.id]), {'stars': 9}).status_code, 400)
        self.assertEqual(WorkshopPlay.objects.get().stars, 4)
        # список
        page = self.client.get(reverse('workshop')).content.decode()
        self.assertIn('Циклы', page)
        self.assertIn('Мастерская игр', self.client.get(reverse('codegames')).content.decode())

    def test_author_does_not_earn_from_own_play_and_revision_needs_comment(self):
        g = self._create()
        self.client.force_login(self.admin)
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'revision'})
        g.refresh_from_db()
        self.assertEqual(g.status, 'pending')
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'revision', 'comment': 'Добавь правила'})
        g.refresh_from_db()
        self.assertEqual(g.status, 'revision')
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'publish'})
        self.client.force_login(self.ua)
        self.client.post(reverse('workshop_played', args=[g.id]))
        self.assertFalse(WorkshopPlay.objects.exists())

    def test_draft_and_other_student_cannot_edit(self):
        g = self._create(submit=False)
        self.assertEqual(g.status, 'draft')
        self.client.force_login(self.up)
        self.assertEqual(self.client.get(reverse('workshop_edit', args=[g.id])).status_code, 404)


class WorkshopPagesRenderTests(WorkshopTests):
    def test_pages_render_for_everyone(self):
        g = self._create()
        for u, urls in [(self.ua, ['workshop', 'workshop_new', ('workshop_game', g.id), ('workshop_edit', g.id)]),
                        (self.admin, ['workshop', 'workshop_review', ('workshop_game', g.id)])]:
            self.client.force_login(u)
            for name in urls:
                url = reverse(name[0], args=[name[1]]) if isinstance(name, tuple) else reverse(name)
                self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.force_login(self.admin)
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'publish'})
        self.client.force_login(self.up)
        page = self.client.get(reverse('workshop_game', args=[g.id])).content.decode()
        self.assertIn('Оцени игру', page)
        self.assertIn('sandbox="allow-scripts', page)
        self.client.force_login(User.objects.create_user('t2', password='p', is_staff=True))
        self.assertContains(self.client.get(reverse('games_hub')), 'Мастерская игр')


class WorkshopSizeTests(WorkshopTests):
    def test_four_megabyte_game_accepted_six_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.ua)
        big = GAME.replace('<h1>', '<!--' + 'x' * 4_000_000 + '--><h1>')
        self.client.post(reverse('workshop_new'), {'title': 'Большая', 'description': 'd', 'subject': 'Математика',
                                                   'html': big, 'submit': '1'})
        self.assertTrue(WorkshopGame.objects.filter(title='Большая').exists())
        huge = SimpleUploadedFile('g.html', ('x' * 6_000_000).encode(), content_type='text/html')
        r = self.client.post(reverse('workshop_new'), {'title': 'Огромная', 'description': 'd', 'subject': 'Математика',
                                                       'html_file': huge, 'submit': '1'})
        self.assertContains(r, 'больше 5 МБ')
        self.assertFalse(WorkshopGame.objects.filter(title='Огромная').exists())


class WorkshopUpdateLikeTests(WorkshopTests):
    def _published(self):
        g = self._create()
        self.client.force_login(self.admin)
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'publish'})
        g.refresh_from_db()
        return g

    def test_update_keeps_current_version_until_approved(self):
        g = self._published()
        self.client.force_login(self.ua)
        new = GAME.replace('Игра', 'Игра v2')
        self.client.post(reverse('workshop_edit', args=[g.id]), {'title': 'Циклы 2', 'description': 'Учит for', 'subject': 'Информатика',
                                                              'html': new, 'submit': '1'})
        g.refresh_from_db()
        self.assertEqual((g.status, g.upd_status, g.title), ('published', 'pending', 'Циклы'))
        self.client.force_login(self.up)                 # игроки видят старую версию
        self.assertContains(self.client.get(reverse('workshop')), 'Циклы')
        self.assertNotIn('v2', self.client.get(reverse('workshop_frame', args=[g.id]) + '?v=new').content.decode())
        self.client.force_login(self.admin)              # проверяющий видит новую
        self.assertIn('v2', self.client.get(reverse('workshop_frame', args=[g.id]) + '?v=new').content.decode())
        self.assertContains(self.client.get(reverse('workshop_review')), 'обновление')
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'revision', 'comment': 'Добавь уровни'})
        g.refresh_from_db()
        self.assertEqual((g.status, g.upd_status), ('published', 'revision'))
        self.client.force_login(self.ua)
        self.client.post(reverse('workshop_edit', args=[g.id]), {'title': 'Циклы 2', 'description': 'Учит for', 'subject': 'Информатика',
                                                              'html': new, 'submit': '1'})
        self.client.force_login(self.admin)
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'publish'})
        g.refresh_from_db()
        self.assertEqual((g.status, g.upd_status, g.title, g.version), ('published', '', 'Циклы 2', 2))
        self.assertIn('v2', g.html)
        self.assertEqual(CoinTransaction.objects.filter(student=self.author, key__startswith='ws:pub:').count(), 1)

    def test_likes_and_teacher_sees_audience(self):
        g = self._published()
        self.client.force_login(self.up)
        self.assertTrue(self.client.post(reverse('workshop_like', args=[g.id])).json()['on'])
        self.client.post(reverse('workshop_played', args=[g.id]))
        self.client.post(reverse('workshop_rate', args=[g.id]), {'stars': 5})
        self.assertNotContains(self.client.get(reverse('workshop_game', args=[g.id])), 'Кто играл, оценил')
        t = User.objects.create_user('tt', password='p', is_staff=True)
        self.client.force_login(t)
        page = self.client.get(reverse('workshop_game', args=[g.id])).content.decode()
        self.assertIn('Кто играл, оценил', page)
        self.assertIn('Игрок Один', page)
        self.assertIn('5 ⭐', page)
        self.client.force_login(self.up)
        self.assertFalse(self.client.post(reverse('workshop_like', args=[g.id])).json()['on'])


class NewsLikersTests(TestCase):
    def test_teacher_sees_who_liked(self):
        from .models import NewsLike, NewsPost
        a = User.objects.create_superuser('na', 'n@x.kz', 'p')
        u = User.objects.create_user('nl', password='p')
        Student.objects.create(user=u, full_name='Лайкнувший Ученик', school_class='7A')
        p = NewsPost.objects.create(title='N', body='b', author=a)
        NewsLike.objects.create(post=p, user=u)
        self.client.force_login(a)
        self.assertContains(self.client.get(f'/news/{p.id}/'), 'Лайкнувший Ученик')
        self.client.force_login(u)
        self.assertNotContains(self.client.get(f'/news/{p.id}/'), 'кто лайкнул')


class WorkshopQuickCommentTests(TestCase):
    def test_quick_comments_and_no_checklist(self):
        from . import workshop_views
        src = open(workshop_views.__file__.replace('workshop_views.py', 'templates/workshop_game.html'), encoding='utf-8').read()
        self.assertNotIn('name="c_{{ k }}"', src)
        self.assertIn('quick_comments.html', src)
        self.assertTrue(any('не работает' in ru for ru, kk in workshop_views.QUICK_COMMENTS))
