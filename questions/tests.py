from datetime import timedelta
from unittest.mock import MagicMock, patch

import jwt
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Profile
from questions.models import Answer, AnswerLike, Question, QuestionLike, Tag
from questions.services import compute_best_members, compute_popular_tags, generate_centrifugo_token
from questions.tasks import (
    publish_new_answer_to_centrifugo,
    send_new_answer_email,
    update_best_members_cache,
    update_popular_tags_cache,
)


class ModelAndManagerTests(TestCase):
    def setUp(self):
        self.user1 = User.objects.create_user('alice', 'alice@example.com', 'password')
        self.user2 = User.objects.create_user('bob', 'bob@example.com', 'password')

        self.tag_python = Tag.objects.create(name='python')
        self.tag_django = Tag.objects.create(name='django')

        self.q1 = Question.objects.create(
            title='Question 1',
            text='Text 1',
            author=self.user1,
            rating=10,
        )
        self.q1.tags.add(self.tag_python)

        self.q2 = Question.objects.create(
            title='Question 2',
            text='Text 2',
            author=self.user2,
            rating=50,
        )
        self.q2.tags.add(self.tag_python, self.tag_django)

    def test_profile_creation(self):
        self.assertTrue(hasattr(self.user1, 'profile'))
        self.assertEqual(str(self.user1.profile), 'alice')

    def test_question_managers(self):
        # new questions
        new_qs = list(Question.objects.new())
        self.assertEqual(new_qs[0].id, self.q2.id)

        # best questions
        best_qs = list(Question.objects.best())
        self.assertEqual(best_qs[0].id, self.q2.id)
        self.assertEqual(best_qs[1].id, self.q1.id)

        # by_tag
        django_qs = list(Question.objects.by_tag('django'))
        self.assertEqual(len(django_qs), 1)
        self.assertEqual(django_qs[0].id, self.q2.id)

    def test_popular_tags(self):
        pop_tags = list(Tag.objects.popular())
        self.assertEqual(pop_tags[0].name, 'python')
        self.assertEqual(pop_tags[1].name, 'django')

    def test_question_like_unique_together(self):
        QuestionLike.objects.create(user=self.user1, question=self.q1, value=1)
        with self.assertRaises(IntegrityError):
            QuestionLike.objects.create(user=self.user1, question=self.q1, value=1)

    def test_answer_like_unique_together(self):
        ans = Answer.objects.create(question=self.q1, author=self.user2, text='Ans')
        AnswerLike.objects.create(user=self.user1, answer=ans, value=1)
        with self.assertRaises(IntegrityError):
            AnswerLike.objects.create(user=self.user1, answer=ans, value=1)


class ViewTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user('tester', 'tester@example.com', 'password')
        self.tag = Tag.objects.create(name='web')
        self.question = Question.objects.create(
            title='Test Question',
            text='What is web?',
            author=self.user,
            rating=5,
        )
        self.question.tags.add(self.tag)
        self.answer = Answer.objects.create(
            question=self.question,
            author=self.user,
            text='Web is the Internet.',
            is_correct=True,
        )

    def test_index_view(self):
        response = self.client.get(reverse('index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Test Question')

    def test_hot_view(self):
        response = self.client.get(reverse('hot'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Test Question')

    def test_tag_view_success(self):
        response = self.client.get(reverse('tag', kwargs={'tag_id': self.tag.id}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Test Question')

    def test_tag_view_with_slash_name(self):
        cpp_tag = Tag.objects.create(name='C/C++')
        self.question.tags.add(cpp_tag)
        response = self.client.get(cpp_tag.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Test Question')

    def test_tag_view_404(self):
        response = self.client.get(reverse('tag', kwargs={'tag_id': 999999}))
        self.assertEqual(response.status_code, 404)

    def test_inactive_question_and_answer_hidden(self):
        inactive_q = Question.objects.create(
            title='Hidden Question',
            text='Hidden text',
            author=self.user,
            is_active=False,
        )
        inactive_a = Answer.objects.create(
            question=self.question,
            author=self.user,
            text='Hidden answer',
            is_active=False,
        )
        self.assertNotContains(self.client.get(reverse('index')), inactive_q.title)
        self.assertEqual(
            self.client.get(reverse('question', kwargs={'question_id': inactive_q.id})).status_code,
            404,
        )
        q_resp = self.client.get(reverse('question', kwargs={'question_id': self.question.id}))
        self.assertNotContains(q_resp, inactive_a.text)

    def test_like_zero_value_and_build_version(self):
        like = QuestionLike.objects.create(user=self.user, question=self.question, value=0)
        self.assertEqual(like.value, 0)
        from django.conf import settings
        response = self.client.get(reverse('index'))
        self.assertContains(response, f'?v={settings.BUILD_VERSION}')

    def test_question_view_success(self):
        response = self.client.get(reverse('question', kwargs={'question_id': self.question.id}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Test Question')
        self.assertContains(response, 'Web is the Internet.')

    def test_question_view_404(self):
        response = self.client.get(reverse('question', kwargs={'question_id': 999999}))
        self.assertEqual(response.status_code, 404)

    def test_empty_state_questions(self):
        Question.objects.all().delete()
        response = self.client.get(reverse('index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No questions yet.')

    def test_empty_state_answers(self):
        Answer.objects.all().delete()
        response = self.client.get(reverse('question', kwargs={'question_id': self.question.id}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No answers yet for this question.')


class AskAndAnswerFormTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.author = User.objects.create_user('author', 'author@example.com', 'password123')
        self.other_user = User.objects.create_user('other', 'other@example.com', 'password123')
        self.question = Question.objects.create(
            title='Existing Question',
            text='Existing question body text.',
            author=self.author,
        )

    def test_ask_requires_login(self):
        response = self.client.get(reverse('ask'))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('ask')}")

    def test_ask_post_valid_creates_question_and_tags(self):
        self.client.force_login(self.author)
        response = self.client.post(reverse('ask'), {
            'title': 'How to use Docker with Django?',
            'text': 'I want to deploy my Django app using docker compose.',
            'tags': 'docker, django, postgres',
        })
        new_q = Question.objects.get(title='How to use Docker with Django?')
        self.assertRedirects(response, new_q.get_absolute_url())
        self.assertEqual(new_q.author, self.author)
        self.assertEqual(new_q.tags.count(), 3)
        self.assertTrue(new_q.tags.filter(name='docker').exists())

    def test_ask_post_invalid_too_many_tags(self):
        self.client.force_login(self.author)
        response = self.client.post(reverse('ask'), {
            'title': 'Test title',
            'text': 'Test text body',
            'tags': 't1, t2, t3, t4, t5, t6',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'You can add no more than 5 tags.')
        self.assertFalse(Question.objects.filter(title='Test title').exists())

    def test_ask_post_invalid_tag_characters(self):
        self.client.force_login(self.author)
        response = self.client.post(reverse('ask'), {
            'title': 'C++ question',
            'text': 'Some text body',
            'tags': 'c/c++, python',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'contains invalid characters')
        self.assertFalse(Question.objects.filter(title='C++ question').exists())

    def test_post_answer_unauthorized_redirects_to_login(self):
        response = self.client.post(
            reverse('question', kwargs={'question_id': self.question.id}),
            {'text': 'Unauthorized answer'}
        )
        self.assertRedirects(response, f"{reverse('login')}?next={self.question.get_absolute_url()}")
        self.assertEqual(self.question.answers.count(), 0)

    def test_post_answer_authorized_creates_answer(self):
        self.client.force_login(self.other_user)
        response = self.client.post(
            reverse('question', kwargs={'question_id': self.question.id}),
            {'text': 'Here is the working solution.'}
        )
        self.question.refresh_from_db()
        self.assertEqual(self.question.answers_count, 1)
        new_answer = self.question.answers.first()
        self.assertIn(f'#answer-{new_answer.id}', response.url)
        self.assertEqual(new_answer.author, self.other_user)


class AjaxInteractionTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.author = User.objects.create_user('author', 'author@example.com', 'password123')
        self.voter = User.objects.create_user('voter', 'voter@example.com', 'password123')
        self.question = Question.objects.create(
            title='Sample Question',
            text='Sample text',
            author=self.author,
            rating=0,
        )
        self.answer = Answer.objects.create(
            question=self.question,
            author=self.voter,
            text='Sample answer',
            rating=0,
            is_correct=False,
        )

    def test_vote_question_unauthorized(self):
        response = self.client.post(reverse('vote_question'), {'object_id': self.question.id, 'value': 1})
        self.assertEqual(response.status_code, 401)
        data = response.json()
        self.assertEqual(data.get('error'), 'auth_required')

    def test_vote_question_authorized_upvote_and_cancel(self):
        self.client.force_login(self.voter)
        # 1. Upvote
        response = self.client.post(reverse('vote_question'), {'object_id': self.question.id, 'value': 1})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['rating'], 1)
        self.assertEqual(data['user_vote'], 1)

        # 2. Clicking same vote sets value to 0 (keeps row instead of deleting)
        response2 = self.client.post(reverse('vote_question'), {'object_id': self.question.id, 'value': 1})
        self.assertEqual(response2.status_code, 200)
        data2 = response2.json()
        self.assertEqual(data2['rating'], 0)
        self.assertEqual(data2['user_vote'], 0)
        self.assertEqual(QuestionLike.objects.get(user=self.voter, question=self.question).value, 0)

    def test_vote_button_state_rendered_on_server(self):
        # Anonymous user sees disabled buttons
        anon_resp = self.client.get(reverse('index'))
        self.assertContains(anon_resp, 'disabled title="Log in to vote"')

        # Authenticated user votes and sees active state on reload
        self.client.force_login(self.voter)
        self.client.post(reverse('vote_question'), {'object_id': self.question.id, 'value': 1})
        auth_resp = self.client.get(reverse('index'))
        self.assertContains(auth_resp, 'js-vote-btn active')
        self.assertContains(auth_resp, 'aria-pressed="true"')

    def test_mark_correct_invalid_answer_id_returns_400(self):
        self.client.force_login(self.author)
        response = self.client.post(reverse('mark_correct'), {'answer_id': 'abc'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json().get('error'), 'invalid_data')

    def test_vote_answer_authorized(self):
        self.client.force_login(self.author)
        response = self.client.post(reverse('vote_answer'), {'object_id': self.answer.id, 'value': 1})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['rating'], 1)

    def test_mark_correct_unauthorized(self):
        response = self.client.post(reverse('mark_correct'), {'answer_id': self.answer.id})
        self.assertEqual(response.status_code, 401)

    def test_mark_correct_by_non_author_forbidden(self):
        # voter is NOT the author of the question
        self.client.force_login(self.voter)
        response = self.client.post(reverse('mark_correct'), {'answer_id': self.answer.id})
        self.assertEqual(response.status_code, 403)
        data = response.json()
        self.assertEqual(data['error'], 'forbidden')
        self.answer.refresh_from_db()
        self.assertFalse(self.answer.is_correct)

    def test_mark_correct_by_author_success(self):
        # author OF THE QUESTION toggles correct
        self.client.force_login(self.author)
        response = self.client.post(reverse('mark_correct'), {'answer_id': self.answer.id})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        self.assertTrue(data['is_correct'])
        self.answer.refresh_from_db()
        self.assertTrue(self.answer.is_correct)

        # Toggle back
        response2 = self.client.post(reverse('mark_correct'), {'answer_id': self.answer.id})
        self.assertEqual(response2.status_code, 200)
        self.assertFalse(response2.json()['is_correct'])


class FullTextSearchTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user('searcher', 'search@example.com', 'password123')
        self.q_django = Question.objects.create(
            title='How to configure Django with Celery?',
            text='Need help setting up Redis broker for Celery workers.',
            author=self.user,
            rating=15,
        )
        self.q_other = Question.objects.create(
            title='PostgreSQL vacuum tuning',
            text='Best practices for autovacuum performance.',
            author=self.user,
            rating=5,
        )

    def test_search_queryset_prefix_and_rank(self):
        results = list(Question.objects.search('djang'))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].id, self.q_django.id)

        body_results = list(Question.objects.search('broker'))
        self.assertEqual(len(body_results), 1)
        self.assertEqual(body_results[0].id, self.q_django.id)

    def test_search_suggestions_api(self):
        short_resp = self.client.get(reverse('search_suggestions'), {'q': 'd'})
        self.assertEqual(short_resp.status_code, 200)
        self.assertEqual(short_resp.json()['results'], [])

        resp = self.client.get(reverse('search_suggestions'), {'q': 'celer'})
        self.assertEqual(resp.status_code, 200)
        results = resp.json()['results']
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['id'], self.q_django.id)
        self.assertEqual(results[0]['url'], self.q_django.get_absolute_url())

    def test_index_search_filter(self):
        resp = self.client.get(reverse('index'), {'q': 'autovacuum'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, self.q_other.title)
        self.assertNotContains(resp, self.q_django.title)


class CacheAndTasksTests(TestCase):
    def setUp(self):
        self.u1 = User.objects.create_user('top_user', 'top@example.com', 'pass12345')
        self.u2 = User.objects.create_user('old_user', 'old@example.com', 'pass12345')
        self.tag_recent = Tag.objects.create(name='recent_tag')
        self.tag_old = Tag.objects.create(name='old_tag')

        self.q_recent = Question.objects.create(
            title='Recent Q',
            text='Text',
            author=self.u1,
            rating=25,
        )
        self.q_recent.tags.add(self.tag_recent)

        self.q_old = Question.objects.create(
            title='Old Q',
            text='Text',
            author=self.u2,
            rating=100,
        )
        self.q_old.tags.add(self.tag_old)
        Question.objects.filter(pk=self.q_old.pk).update(
            created_at=timezone.now() - timedelta(days=120)
        )

    def test_compute_popular_tags_last_3_months(self):
        tags = compute_popular_tags()
        names = [t['name'] for t in tags]
        self.assertIn('recent_tag', names)
        self.assertNotIn('old_tag', names)

    def test_compute_best_members_last_week(self):
        members = compute_best_members()
        names = [m['display_name'] for m in members]
        self.assertEqual(names[0], 'top_user')
        self.assertNotIn('old_user', names)

    @override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
    def test_celery_cache_tasks(self):
        self.assertEqual(update_popular_tags_cache(), 1)
        self.assertEqual(update_best_members_cache(), 1)


class CentrifugoAndEmailTasksTests(TestCase):
    def setUp(self):
        self.author = User.objects.create_user('q_author', 'q_author@example.com', 'password123')
        self.answerer = User.objects.create_user('q_answerer', 'ans@example.com', 'password123')
        self.question = Question.objects.create(
            title='Realtime Question',
            text='How does Centrifugo work?',
            author=self.author,
        )
        self.answer = Answer.objects.create(
            question=self.question,
            author=self.answerer,
            text='Using WebSockets and Redis!',
        )

    def test_generate_centrifugo_token(self):
        token = generate_centrifugo_token(self.author)
        decoded = jwt.decode(token, settings.CENTRIFUGO_TOKEN_HMAC_SECRET, algorithms=['HS256'])
        self.assertEqual(decoded['sub'], str(self.author.id))
        self.assertIn('exp', decoded)

    @patch('questions.tasks.requests.post')
    def test_publish_new_answer_to_centrifugo(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {'result': {}}
        mock_post.return_value = mock_resp

        res = publish_new_answer_to_centrifugo(self.question.id, {'id': self.answer.id, 'text': 'Hi'})
        self.assertEqual(res, {'result': {}})
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        self.assertEqual(kwargs['json']['params']['channel'], f'question:{self.question.id}')
        self.assertEqual(kwargs['headers']['X-API-Key'], settings.CENTRIFUGO_API_KEY)

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_send_new_answer_email(self):
        sent = send_new_answer_email(self.question.id, self.answer.id)
        self.assertTrue(sent)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['q_author@example.com'])
        self.assertIn(self.question.title, mail.outbox[0].subject)
        self.assertIn(self.answer.text, mail.outbox[0].body)

    @patch('questions.views.send_new_answer_email.delay')
    @patch('questions.views.publish_new_answer_to_centrifugo.delay')
    def test_answer_post_dispatches_celery_tasks(self, mock_centrifugo_delay, mock_email_delay):
        client = Client()
        client.force_login(self.answerer)
        response = client.post(
            reverse('question', kwargs={'question_id': self.question.id}),
            {'text': 'Async task answer'},
        )
        self.assertEqual(response.status_code, 302)
        mock_centrifugo_delay.assert_called_once()
        mock_email_delay.assert_called_once()
