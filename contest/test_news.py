from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from .models import NewsComment, NewsLike, NewsPost, Student


class NewsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.t = User.objects.create_user('t', password='p', is_staff=True, first_name='Нурмаш')
        self.u = User.objects.create_user('s', password='p')
        self.st = Student.objects.create(user=self.u, full_name='Айдана Сапар', school_class='7A')

    def test_teacher_posts_students_like_and_comment(self):
        self.client.force_login(self.t)
        r = self.client.post(reverse('news_new'), {'title': '7A — чемпионы!', 'body': 'Первое место.\n\nhttps://example.com'})
        post = NewsPost.objects.get()
        self.assertRedirects(r, reverse('news_detail', args=[post.id]))
        self.client.force_login(self.u)
        page = self.client.get(reverse('news_list')).content.decode()        # точка «новое» была у ученика
        self.assertIn('7A — чемпионы!', page)
        self.assertIn('href="https://example.com"', self.client.get(reverse('news_detail', args=[post.id])).content.decode())
        self.assertEqual(self.client.post(reverse('news_like', args=[post.id])).json(), {'liked': True, 'count': 1})
        self.assertEqual(self.client.post(reverse('news_like', args=[post.id])).json(), {'liked': False, 'count': 0})
        self.client.post(reverse('news_comment', args=[post.id]), {'text': 'Ура! <script>x</script>'})
        self.client.post(reverse('news_comment', args=[post.id]), {'text': 'спам'})          # слишком быстро
        self.assertEqual(NewsComment.objects.count(), 1)
        html = self.client.get(reverse('news_detail', args=[post.id])).content.decode()
        self.assertIn('Айдана Сапар', html); self.assertNotIn('<script>x</script>', html)
        self.assertNotEqual(self.client.get(reverse('news_new')).status_code, 200)          # ученик не пишет новости
        c = NewsComment.objects.get()
        self.client.force_login(self.t)
        self.client.post(reverse('news_comment_delete', args=[c.id]))                       # учитель удаляет
        self.assertEqual(NewsComment.objects.count(), 0)

    def test_unseen_dot(self):
        from .news_views import unseen_news
        NewsPost.objects.create(title='a', body='b', author=self.t)
        self.assertTrue(unseen_news(self.u))
        self.client.force_login(self.u)
        self.assertIn('bg-danger rounded-circle', self.client.get('/').content.decode())
        self.client.get(reverse('news_list'))
        self.assertFalse(unseen_news(self.u))


class NewsMentionTests(TestCase):
    def test_mention_renders_avatar_and_banner(self):
        from django.contrib.auth.models import User
        from django.template import Context, Template
        from .models import Student
        u = User.objects.create_user('mz', password='x')
        Student.objects.create(user=u, full_name='Михаил Железный', school_class='6A', name_banner='fire')
        out = Template('{% load news_tags %}{% news_body b %}').render(Context({'b': 'Победил @[Железный Михаил]!\n\nИ @[Нет Такого] <script>'}))
        self.assertIn('news-mention', out)
        self.assertIn('b-fire', out)
        self.assertIn('pf-avatar', out)
        self.assertIn('6A', out)
        self.assertIn('<b>Нет Такого</b>', out)
        self.assertNotIn('<script>', out)
        self.assertNotIn('@[', out)


class NewsPinnedOrderTests(TestCase):
    def test_pinned_post_is_first(self):
        from django.contrib.auth.models import User
        from .models import NewsLike, NewsPost
        a = User.objects.create_superuser('pa', 'p@x.kz', 'p')
        old = NewsPost.objects.create(title='Старая закреплённая', body='x', author=a, pinned=True)
        NewsPost.objects.create(title='Новая', body='y', author=a)
        NewsLike.objects.create(post=old, user=a)
        self.client.force_login(a)
        page = self.client.get('/news/').content.decode()
        self.assertLess(page.index('Старая закреплённая'), page.index('Новая'))
