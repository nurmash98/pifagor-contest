from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import NewsPost, Teacher


def _png():
    from PIL import Image
    b = BytesIO()
    Image.new('RGB', (800, 500), (200, 50, 50)).save(b, 'PNG')
    return SimpleUploadedFile('me.png', b.getvalue(), content_type='image/png')


class TeacherProfileTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user('teach1', password='Old-pass-123', is_staff=True)
        Teacher.objects.create(user=self.u, full_name='Учитель Тест')
        self.client.force_login(self.u)

    def test_photo_shown_in_news_and_nav(self):
        self.client.post(reverse('teacher_profile'), {'act': 'photo', 'photo': _png()})
        t = Teacher.objects.get(user=self.u)
        self.assertEqual(t.photo_ver, 1)
        r = self.client.get(reverse('teacher_photo', args=[self.u.id]))
        self.assertEqual(r['Content-Type'], 'image/webp')
        from PIL import Image
        self.assertEqual(Image.open(BytesIO(r.content)).size, (320, 320))
        NewsPost.objects.create(title='N', body='b', author=self.u)
        self.assertIn(f'/teacher/photo/{self.u.id}/?v=1', self.client.get('/news/').content.decode())
        self.assertIn(f'/teacher/photo/{self.u.id}/?v=1', self.client.get(reverse('teacher_profile')).content.decode())
        self.client.post(reverse('teacher_profile'), {'act': 'photo', 'photo': SimpleUploadedFile('x.png', b'nope')})
        self.assertEqual(Teacher.objects.get(user=self.u).photo_ver, 1)

    def test_change_login_needs_password_and_unique(self):
        User.objects.create_user('busy', password='x')
        self.client.post(reverse('teacher_profile'), {'act': 'login', 'username': 'newlogin', 'password': 'wrong'})
        self.assertEqual(User.objects.get(pk=self.u.pk).username, 'teach1')
        self.client.post(reverse('teacher_profile'), {'act': 'login', 'username': 'Busy', 'password': 'Old-pass-123'})
        self.assertEqual(User.objects.get(pk=self.u.pk).username, 'teach1')
        self.client.post(reverse('teacher_profile'), {'act': 'login', 'username': 'bad login', 'password': 'Old-pass-123'})
        self.assertEqual(User.objects.get(pk=self.u.pk).username, 'teach1')
        self.client.post(reverse('teacher_profile'), {'act': 'login', 'username': 'newlogin', 'password': 'Old-pass-123'})
        self.assertEqual(User.objects.get(pk=self.u.pk).username, 'newlogin')

    def test_change_password_keeps_session(self):
        self.client.post(reverse('teacher_profile'), {'act': 'password', 'old_password': 'Old-pass-123',
                                                      'new_password1': 'Brand-new-77', 'new_password2': 'Brand-new-77'})
        self.assertTrue(User.objects.get(pk=self.u.pk).check_password('Brand-new-77'))
        self.assertEqual(self.client.get(reverse('teacher_profile')).status_code, 200)

    def test_students_have_no_access(self):
        s = User.objects.create_user('stud', password='x')
        self.client.force_login(s)
        self.assertNotEqual(self.client.get(reverse('teacher_profile')).status_code, 200)

    def test_admin_without_teacher_record_gets_one(self):
        a = User.objects.create_superuser('boss', 'b@x.kz', 'p')
        self.client.force_login(a)
        self.assertEqual(self.client.get(reverse('teacher_profile')).status_code, 200)
        self.assertTrue(Teacher.objects.filter(user=a).exists())


class StaffWithoutTeacherTests(TestCase):
    def test_no_teacher_record_created_for_plain_staff(self):
        u = User.objects.create_user('staffonly', password='Old-pass-123', is_staff=True)
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse('teacher_profile')).status_code, 200)
        self.assertFalse(Teacher.objects.filter(user=u).exists())
        self.client.post(reverse('teacher_profile'), {'act': 'password', 'old_password': 'Old-pass-123',
                                                      'new_password1': 'Brand-new-77', 'new_password2': 'Brand-new-77'})
        self.assertTrue(User.objects.get(pk=u.pk).check_password('Brand-new-77'))
