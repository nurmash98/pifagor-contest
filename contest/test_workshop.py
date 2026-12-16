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


class WorkshopKindsTests(TestCase):
    def setUp(self):
        import io, zipfile
        self.io, self.zipfile = io, zipfile
        self.ua = User.objects.create_user('k6', password='p')
        self.st = Student.objects.create(user=self.ua, full_name='Автор Шестой', school_class='6A')
        self.admin = User.objects.create_superuser('adm2', 'b@x.kz', 'p')

    def _zip(self, files):
        b = self.io.BytesIO()
        with self.zipfile.ZipFile(b, 'w') as z:
            for n, c in files.items():
                z.writestr(n, c)
        return b.getvalue()

    def _post(self, kind, **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.ua)
        data = {'title': 'Игра ' + kind, 'description': 'Учит', 'subject': 'Информатика', 'kind': kind, 'submit': '1'}
        for k, v in extra.items():
            data[k] = SimpleUploadedFile(v[0], v[1]) if isinstance(v, tuple) else v
        self.client.post(reverse('workshop_new'), data)
        return WorkshopGame.objects.filter(title='Игра ' + kind).first()

    def test_zip_game_served_from_archive(self):
        data = self._zip({'game/index.html': '<script src="js/app.js"></script>', 'game/js/app.js': 'console.log(1)'})
        g = self._post('zip', game_file=('g.zip', data))
        self.assertEqual((g.kind, g.blob_name, bytes(g.blob)), ('zip', 'g.zip', data))
        r = self.client.get(reverse('workshop_frame', args=[g.id]))
        self.assertEqual(r.status_code, 302)
        self.client.logout()                       # песочница без куки — файлы по подписанной ссылке
        idx = self.client.get(r['Location'])
        self.assertEqual(idx.status_code, 200)
        self.assertIn('sandbox allow-scripts', idx['Content-Security-Policy'])
        js = self.client.get(r['Location'].replace('index.html', 'js/app.js'))
        self.assertEqual((js.status_code, js['Access-Control-Allow-Origin']), (200, '*'))
        self.assertEqual(self.client.get(r['Location'].replace('index.html', '../x')).status_code, 404)
        self.assertEqual(self.client.get('/workshop/f/bad-token/index.html').status_code, 404)

    def test_bad_uploads_rejected(self):
        self.assertIsNone(self._post('zip', game_file=('g.zip', self._zip({'readme.txt': 'x'}))))
        self.assertIsNone(self._post('scratch', game_file=('g.sb3', b'nope')))
        self.assertIsNone(self._post('scratchurl', url='https://example.com/1'))

    def test_scratch_python_links(self):
        g = self._post('scratch', game_file=('cat.sb3', self._zip({'project.json': '{"targets": []}'})))
        r = self.client.get(reverse('workshop_frame', args=[g.id]))
        self.assertContains(r, 'scaffolding-min.js')
        self.assertContains(r, '/project.sb3')
        g = self._post('python', html='name = input("Как тебя зовут? ")\nprint("Привет,", name)')
        r = self.client.get(reverse('workshop_frame', args=[g.id]))
        self.assertContains(r, 'pyodide')
        self.assertContains(r, 'print(')
        g = self._post('scratchurl', url='scratch.mit.edu/projects/123456/editor')
        self.assertEqual(g.url, 'https://scratch.mit.edu/projects/123456/')
        self.assertContains(self.client.get(reverse('workshop_game', args=[g.id])), 'projects/123456/embed')
        g = self._post('link', url='example.org/game')
        self.assertContains(self.client.get(reverse('workshop_game', args=[g.id])), 'https://example.org/game')

    def test_published_update_replaces_file_after_review(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        g = self._post('scratch', game_file=('a.sb3', self._zip({'project.json': '{"v": 1}'})))
        self.client.force_login(self.admin)
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'publish'})
        self.client.force_login(self.ua)
        new = self._zip({'project.json': '{"v": 2}'})
        self.client.post(reverse('workshop_edit', args=[g.id]), {'title': g.title, 'description': 'Учит', 'subject': 'Информатика',
                         'kind': 'scratch', 'game_file': SimpleUploadedFile('b.sb3', new), 'submit': '1'})
        g.refresh_from_db()
        self.assertEqual((g.upd_status, bytes(g.upd_blob)), ('pending', new))
        self.assertNotEqual(bytes(g.blob), new)                 # игроки пока играют в старую версию
        self.client.force_login(self.admin)
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'publish'})
        g.refresh_from_db()
        self.assertEqual((bytes(g.blob), g.blob_name, g.upd_blob), (new, 'b.sb3', None))


class WorkshopRejectNoCommentTests(WorkshopKindsTests):
    def test_reject_without_comment(self):
        g = self._post('python', html='print(1)')
        self.client.force_login(self.admin)
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'reject'})
        g.refresh_from_db()
        self.assertEqual(g.status, 'rejected')
        g.status = 'pending'; g.save()
        self.client.post(reverse('workshop_decide', args=[g.id]), {'action': 'revision'})
        g.refresh_from_db()
        self.assertEqual(g.status, 'pending')                    # доработка без комментария — нельзя
