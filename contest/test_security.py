from django.test import TestCase
from django.template import Template, Context
class S(TestCase):
    def test_jsonsafe(self):
        out = Template('<script>var X = {{ v|jsonsafe }};</script>').render(Context({'v': '["</script><b>x&y"]'}))
        self.assertNotIn('</script><b>', out); self.assertIn('\\u003c/script\\u003e', out)
    def test_admin_login_redirect(self):
        r = self.client.get('/admin/login/')
        self.assertEqual(r.status_code, 302); self.assertTrue(r['Location'].startswith('/login/'))
    def test_long_lockout(self):
        from django.contrib.auth.models import User
        from django.core.cache import cache
        cache.clear()
        User.objects.create_user('v', password='right-pass-123')
        for i in range(25):
            cache.delete('login_fail:v')            # обходим минутную блокировку — должна сработать 15-минутная
            r = self.client.post('/login/', {'username': 'v', 'password': f'bad{i}'})
        self.assertContains(r, '15 минут', status_code=429)
        cache.delete('login_fail:v')
        self.assertEqual(self.client.post('/login/', {'username': 'v', 'password': 'right-pass-123'}).status_code, 429)
