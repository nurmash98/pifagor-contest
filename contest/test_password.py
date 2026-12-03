from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from .models import Student


class StudentPasswordTests(TestCase):
    def setUp(self):
        cache.clear()
        self.u = User.objects.create_user('aidana7a', password='old-pass-123')
        Student.objects.create(user=self.u, full_name='Айдана', school_class='7A')
        self.client.force_login(self.u)
        self.url = reverse('profile_password')

    def post(self, old, new1, new2=None):
        return self.client.post(self.url, {'old_password': old, 'new_password1': new1, 'new_password2': new2 or new1, 'username': 'hacker'}, follow=True)

    def test_change_password_keeps_login(self):
        self.assertContains(self.client.get(reverse('profile')), 'Смена пароля')
        self.assertContains(self.post('wrong', 'Kok-Tobe-2026'), 'Текущий пароль введён неверно')
        self.assertContains(self.post('old-pass-123', '12345678'), 'только из цифр')
        self.assertContains(self.post('old-pass-123', 'abc'), 'слишком короткий')
        self.assertContains(self.post('old-pass-123', 'Kok-Tobe-2026', 'Kok-Tobe-2027'), 'не совпадают')
        r = self.post('old-pass-123', 'Kok-Tobe-2026')
        self.assertContains(r, 'Пароль изменён')
        self.u.refresh_from_db()
        self.assertEqual(self.u.username, 'aidana7a')                    # логин не меняется
        self.assertTrue(self.u.check_password('Kok-Tobe-2026'))
        self.assertEqual(self.client.get(reverse('profile')).status_code, 200)   # остался в системе

    def test_lockout_after_wrong_old_passwords(self):
        for _ in range(5):
            self.post('wrong', 'Kok-Tobe-2026')
        self.assertContains(self.post('old-pass-123', 'Kok-Tobe-2026'), 'через 10 минут')
