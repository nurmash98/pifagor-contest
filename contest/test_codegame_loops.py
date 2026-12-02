import random
from django.test import TestCase
from . import codegame as cg


class LoopQuestionsTests(TestCase):
    def test_for_and_while_topics_have_working_questions(self):
        self.assertIn('@for', dict(cg.TOPICS)); self.assertIn('@while', dict(cg.TOPICS))
        for tag in ('@for', '@while'):
            pool = [t for t in cg.bank() if tag in t['tags']]
            self.assertGreaterEqual(len(pool), 30)
            rng = random.Random(7)
            for tpl in pool:
                self.assertIsNotNone(cg.make_question(tpl, rng), tpl['title'])
