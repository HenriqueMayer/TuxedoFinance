# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Chat interface views: ownership, CSRF, writes, streaming and fallbacks.

The runner functions are replaced by ``support_chat.RunnerDouble``, so these
tests do not depend on package 5.3 and never contact a provider.
"""
import json
from unittest.mock import patch

from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from assistant.models import Conversation, GenerationRun, Message, ToolInvocation
from assistant.tests.support_chat import (
    READY_SETTINGS, RunnerDouble, conversation_with_reply, legacy_conversation, make_user, ready,
)

WRITE = ('INSERT', 'UPDATE', 'DELETE')


def events(response):
    """Parse a Server-Sent Events body into ``(kind, data)`` pairs."""
    body = b''.join(response.streaming_content).decode('utf-8')
    parsed = []
    for block in body.strip().split('\n\n'):
        lines = dict(line.split(': ', 1) for line in block.split('\n'))
        parsed.append((lines['event'], json.loads(lines['data'])))
    return parsed


@READY_SETTINGS
class ChatViewTestCase(TestCase):
    def setUp(self):
        self.owner = make_user('chat-owner')
        self.other = make_user('chat-other')
        ready(self.owner)
        self.conversation, self.run = conversation_with_reply(self.owner)
        self.client.force_login(self.owner)

    def url(self, name, conversation=None):
        target = conversation or self.conversation
        return reverse(f'assistant:{name}', args=[target.pk])


class OwnershipTests(ChatViewTestCase):
    def test_another_users_conversation_is_404_for_every_route(self):
        foreign, _run = conversation_with_reply(self.other, title='Private of other')
        with RunnerDouble() as double:
            self.assertEqual(self.client.get(self.url('conversation', foreign)).status_code, 404)
            for name in ('send', 'stop', 'rename', 'delete', 'export'):
                response = self.client.post(self.url(name, foreign), {'text': 'Hi', 'title': 'Mine'})
                self.assertEqual(response.status_code, 404, name)
        self.assertEqual(double.calls, [])
        foreign.refresh_from_db()
        self.assertEqual(foreign.title, 'Private of other')
        self.assertEqual(foreign.messages.count(), 2)

    def test_list_shows_only_own_conversations(self):
        conversation_with_reply(self.other, title='Private of other')
        with RunnerDouble():
            response = self.client.get(reverse('assistant:conversations'))
        self.assertContains(response, 'Spending')
        self.assertNotContains(response, 'Private of other')

    def test_anonymous_user_is_sent_to_login(self):
        self.client.logout()
        response = self.client.get(reverse('assistant:conversations'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response['Location'])

    @override_settings(ASSISTANT_ENABLED=False)
    def test_installation_gate_refuses_every_view(self):
        with RunnerDouble() as double:
            self.assertEqual(self.client.get(reverse('assistant:conversations')).status_code, 404)
            self.assertEqual(self.client.get(self.url('conversation')).status_code, 404)
            self.assertEqual(self.client.post(self.url('send'), {'text': 'Hi'}).status_code, 404)
        self.assertEqual(double.calls, [])


class MethodAndCsrfTests(ChatViewTestCase):
    def test_get_on_post_routes_is_refused(self):
        with RunnerDouble() as double:
            self.assertEqual(self.client.get(reverse('assistant:new')).status_code, 405)
            for name in ('send', 'stop', 'rename', 'delete', 'export'):
                self.assertEqual(self.client.get(self.url(name)).status_code, 405, name)
        self.assertEqual(double.calls, [])

    def test_post_without_csrf_token_is_refused(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        with RunnerDouble() as double:
            for name in ('send', 'stop', 'rename', 'delete', 'export'):
                response = client.post(self.url(name), {'text': 'Hi', 'title': 'New'})
                self.assertEqual(response.status_code, 403, name)
            self.assertEqual(client.post(reverse('assistant:new'), {'text': 'Hi'}).status_code, 403)
        self.assertEqual(double.calls, [])
        self.assertTrue(Conversation.objects.filter(pk=self.conversation.pk, title='Spending').exists())
        self.assertEqual(Conversation.objects.filter(user=self.owner).count(), 1)

    def test_post_with_csrf_token_is_accepted(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        page = client.get(self.url('conversation'))
        token = page.cookies['csrftoken'].value
        response = client.post(self.url('rename'), {'title': 'Renamed', 'csrfmiddlewaretoken': token})
        self.assertEqual(response.status_code, 303)


class ReadWithoutWritesTests(ChatViewTestCase):
    def test_pages_neither_write_nor_contact_a_provider(self):
        legacy = legacy_conversation(self.owner)
        with patch('assistant.providers.get_adapter') as adapter, RunnerDouble() as double:
            for url in (reverse('assistant:conversations'), self.url('conversation'),
                        self.url('conversation', legacy), reverse('assistant:conversations') + '?page=9'):
                with CaptureQueriesContext(connection) as queries:
                    response = self.client.get(url)
                self.assertEqual(response.status_code, 200, url)
                writes = [query['sql'] for query in queries
                          if query['sql'].lstrip().upper().startswith(WRITE)
                          and 'django_session' not in query['sql']]
                self.assertEqual(writes, [], url)
        adapter.assert_not_called()
        self.assertEqual(double.names(), [])

    def test_pages_are_private_and_not_cached(self):
        with RunnerDouble():
            for url in (reverse('assistant:conversations'), self.url('conversation')):
                response = self.client.get(url)
                self.assertIn('no-store', response['Cache-Control'])
                self.assertIn('private', response['Cache-Control'])
                # "no-referrer" would make the forms send "Origin: null",
                # which the CSRF origin check refuses.
                self.assertNotEqual(response.get('Referrer-Policy'), 'no-referrer')

    def test_composer_is_a_native_private_form(self):
        with RunnerDouble():
            response = self.client.get(self.url('conversation'))
        self.assertContains(response, 'data-assistant-composer')
        self.assertContains(response, f'action="{self.url("send")}"')
        content = response.content.decode()
        composer = content[content.index('id="assistant-composer"') - 200:content.index('data-assistant-composer')]
        self.assertIn('autocomplete="off"', composer)
        self.assertIn('hx-boost="false"', composer)
        self.assertIn('method="post"', composer)


class ReplyDisplayTests(ChatViewTestCase):
    def test_reply_shows_safe_markdown_consulted_tools_and_tokens(self):
        conversation, _run = conversation_with_reply(
            self.owner, reply='**Bold** <script>alert(1)</script> [site](javascript:alert(1)) '
                              '![pixel](https://tracker.test/p.png)')
        with RunnerDouble(consulted=(('list_accounts', 'ok'), ('get_overview', 'error'))):
            response = self.client.get(self.url('conversation', conversation))
        content = response.content.decode()
        self.assertIn('<strong>Bold</strong>', content)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', content)
        self.assertNotIn('<script>alert(1)', content)
        self.assertNotIn('href="javascript:', content)
        self.assertNotIn('src="https://tracker.test', content)
        self.assertIn('site (javascript:alert(1))', content)
        self.assertIn('Consulted: Accounts, Overview (failed)', content)
        self.assertIn('Tokens: 120 in, 30 out', content)

    def test_failed_and_stopped_runs_show_a_translated_note(self):
        failed, _run = conversation_with_reply(self.owner, reply='', status=GenerationRun.Status.FAILED,
                                               error_code='rate_limited', title='Failed')
        stopped, _run = conversation_with_reply(self.owner, reply='Partial', title='Stopped',
                                                status=GenerationRun.Status.CANCELLED, error_code='cancelled')
        long_reply, _run = conversation_with_reply(self.owner, reply='Cut', stop_reason='max_tokens',
                                                   title='Long')
        with RunnerDouble():
            self.assertContains(self.client.get(self.url('conversation', failed)),
                                'The provider refused the request for now. Try again later.')
            self.assertContains(self.client.get(self.url('conversation', stopped)), 'You stopped this reply.')
            self.assertContains(self.client.get(self.url('conversation', long_reply)),
                                'The reply reached the output token limit.')

    def test_unknown_error_code_never_reaches_the_page(self):
        conversation, _run = conversation_with_reply(self.owner, reply='', status=GenerationRun.Status.FAILED,
                                                     error_code='secret_internal_code')
        with RunnerDouble():
            response = self.client.get(self.url('conversation', conversation))
        self.assertContains(response, 'The reply did not complete.')
        self.assertNotContains(response, 'secret_internal_code')

    def test_portuguese_interface(self):
        with RunnerDouble(), self.settings(LANGUAGE_CODE='pt-br'):
            self.client.cookies['django_language'] = 'pt-br'
            response = self.client.get(self.url('conversation'))
        self.assertEqual(response['Content-Language'], 'pt-br')


class LegacyConversationTests(ChatViewTestCase):
    def test_legacy_conversation_is_read_only(self):
        legacy = legacy_conversation(self.owner)
        before = list(Message.objects.filter(conversation=legacy).values_list('pk', 'content'))
        with RunnerDouble() as double:
            page = self.client.get(self.url('conversation', legacy))
            self.assertContains(page, 'Old answer')
            self.assertContains(page, 'Read-only conversation')
            self.assertNotContains(page, 'data-assistant-composer')
            response = self.client.post(self.url('send', legacy), {'text': 'Continue'})
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, 'read-only', status_code=409)
        self.assertEqual(double.calls, [])
        self.assertEqual(list(Message.objects.filter(conversation=legacy).values_list('pk', 'content')), before)

    def test_list_marks_legacy_conversations(self):
        legacy_conversation(self.owner)
        with RunnerDouble():
            response = self.client.get(reverse('assistant:conversations'))
        self.assertContains(response, 'Legacy chat')
        self.assertContains(response, 'Read-only')

    def test_empty_new_conversation_is_not_legacy(self):
        empty = Conversation.objects.create(user=self.owner)
        with RunnerDouble():
            response = self.client.get(self.url('conversation', empty))
        self.assertContains(response, 'data-assistant-composer')


class BlockedComposerTests(ChatViewTestCase):
    def test_blocking_reason_replaces_the_composer(self):
        self.owner.assistant_settings.delete()
        with RunnerDouble():
            for url in (reverse('assistant:conversations'), self.url('conversation')):
                response = self.client.get(url)
                self.assertNotContains(response, 'data-assistant-composer')
                self.assertContains(response, 'data-assistant-blocked="disabled"')
                self.assertContains(response, 'The assistant is off. Turn it on in the Assistant settings.')
                self.assertContains(response, f'href="{reverse("assistant:settings")}"')


class SendTests(ChatViewTestCase):
    def test_streaming_send_answers_server_sent_events(self):
        with RunnerDouble(events=(
            {'kind': 'text', 'text': 'Hello'},
            {'kind': 'tool', 'tool': 'list_accounts', 'status': 'ok'},
            {'kind': 'usage', 'input_tokens': 10, 'output_tokens': 2},
            {'kind': 'done', 'stop_reason': 'completed', 'input_tokens': 10, 'output_tokens': 2},
        )) as double:
            response = self.client.post(self.url('send'), {'text': 'Question?'},
                                        HTTP_ACCEPT='text/event-stream')
            self.assertTrue(response['Content-Type'].startswith('text/event-stream'))
            self.assertIn('no-store', response['Cache-Control'])
            parsed = events(response)
        self.assertEqual([kind for kind, _data in parsed], ['start', 'text', 'tool', 'usage', 'done'])
        self.assertEqual(parsed[0][1]['conversation'], self.url('conversation'))
        self.assertEqual(parsed[1][1], {'text': 'Hello'})
        self.assertEqual(parsed[2][1]['label'], 'Accounts')
        self.assertTrue(parsed[4][1]['message'])
        self.assertEqual(double.names(), ['start_reply', 'stream_reply'])

    def test_error_event_carries_a_translated_note(self):
        with RunnerDouble(events=({'kind': 'text', 'text': 'Part'}, {'kind': 'error', 'code': 'timeout'})):
            response = self.client.post(self.url('send'), {'text': 'Question?'},
                                        HTTP_ACCEPT='text/event-stream')
            parsed = events(response)
        self.assertEqual(parsed[-1], ('error', {'code': 'timeout',
                                                'note': 'The provider did not answer in time.'}))

    def test_send_without_javascript_waits_and_redirects(self):
        with RunnerDouble() as double:
            response = self.client.post(self.url('send'), {'text': 'Question?'})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response['Location'], self.url('conversation') + '#assistant-latest')
        self.assertEqual(double.names(), ['start_reply', 'run_reply', 'stream_reply'])
        self.assertTrue(self.conversation.messages.filter(content='Left to spend: **100.00**').exists())

    def test_refused_start_keeps_the_question_and_sends_nothing(self):
        with RunnerDouble(refuse='monthly_tokens') as double:
            response = self.client.post(self.url('send'), {'text': 'Keep this question'},
                                        HTTP_ACCEPT='text/event-stream')
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response['Content-Type'].startswith('text/html'))
        self.assertContains(response, 'You used the tokens of this month. Nothing was sent.', status_code=409)
        self.assertContains(response, 'Keep this question', status_code=409)
        self.assertEqual(double.names(), ['start_reply'])

    def test_empty_question_is_a_field_error(self):
        with RunnerDouble() as double:
            response = self.client.post(self.url('send'), {'text': '   ‮ '})
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'Enter a question.', status_code=400)
        self.assertEqual(double.calls, [])

    def test_new_with_question_creates_the_conversation_and_streams(self):
        with RunnerDouble() as double:
            response = self.client.post(reverse('assistant:new'), {'text': 'First question\nmore'},
                                        HTTP_ACCEPT='text/event-stream')
            parsed = events(response)
        created = Conversation.objects.exclude(pk=self.conversation.pk).get(user=self.owner)
        self.assertEqual(created.title, 'First question more')
        self.assertEqual(parsed[0][1]['conversation'], self.url('conversation', created))
        self.assertEqual(double.names(), ['start_reply', 'stream_reply'])

    def test_refused_new_leaves_no_conversation(self):
        with RunnerDouble(refuse='already_running'):
            response = self.client.post(reverse('assistant:new'), {'text': 'Question'})
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, 'Tuxedo is still answering another question', status_code=409)
        self.assertEqual(Conversation.objects.filter(user=self.owner).count(), 1)

    def test_new_without_question_creates_an_empty_conversation(self):
        with RunnerDouble() as double:
            response = self.client.post(reverse('assistant:new'))
        created = Conversation.objects.exclude(pk=self.conversation.pk).get(user=self.owner)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response['Location'], self.url('conversation', created))
        self.assertEqual(double.calls, [])


class StopTests(ChatViewTestCase):
    def test_stop_cancels_the_active_run_of_this_conversation(self):
        with RunnerDouble(active=self.run.pk) as double:
            response = self.client.post(self.url('stop'), HTTP_ACCEPT='application/json')
        self.assertEqual(response.json(), {'stopped': True})
        self.assertEqual(double.calls, [('cancel_reply', self.run.pk)])

    def test_stop_ignores_a_run_of_another_conversation(self):
        other, run = conversation_with_reply(self.owner, title='Other')
        with RunnerDouble(active=run.pk) as double:
            response = self.client.post(self.url('stop'))
        self.assertEqual(response.status_code, 303)
        self.assertEqual(double.calls, [])

    def test_active_run_shows_the_native_stop_action(self):
        with RunnerDouble(active=self.run.pk):
            response = self.client.get(self.url('conversation'))
        content = response.content.decode()
        button = content[content.index('data-assistant-stop-button') - 120:content.index('data-assistant-stop-button') + 40]
        self.assertNotIn('hidden', button)
        self.assertIn(f'action="{self.url("stop")}"', content)


class HistoryActionTests(ChatViewTestCase):
    def test_rename_changes_only_the_title(self):
        before = Conversation.objects.get(pk=self.conversation.pk).updated_at
        response = self.client.post(self.url('rename'), {'title': '  Budget‮  review '})
        self.assertEqual(response.status_code, 303)
        renamed = Conversation.objects.get(pk=self.conversation.pk)
        self.assertEqual(renamed.title, 'Budget review')
        self.assertEqual(renamed.updated_at, before)

    def test_invalid_rename_shows_the_error_in_the_open_disclosure(self):
        with RunnerDouble():
            response = self.client.post(self.url('rename'), {'title': ' '})
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'Enter a title.', status_code=400)
        self.assertContains(response, 'assistant-disclosure" open', status_code=400)

    def test_delete_removes_messages_runs_and_tool_records(self):
        ToolInvocation.record(run=self.run, sequence=1, tool='list_accounts', arguments={})
        foreign, foreign_run = conversation_with_reply(self.other)
        with RunnerDouble(active=self.run.pk) as double:
            response = self.client.post(self.url('delete'))
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response['Location'], reverse('assistant:conversations'))
        self.assertEqual(double.calls, [('cancel_reply', self.run.pk)])
        self.assertFalse(Conversation.objects.filter(pk=self.conversation.pk).exists())
        self.assertFalse(GenerationRun.objects.filter(pk=self.run.pk).exists())
        self.assertFalse(ToolInvocation.objects.filter(run_id=self.run.pk).exists())
        self.assertTrue(GenerationRun.objects.filter(pk=foreign_run.pk).exists())

    def test_pagination(self):
        for number in range(24):
            Conversation.objects.create(user=self.owner, title=f'Conversation {number}')
        with RunnerDouble():
            first = self.client.get(reverse('assistant:conversations'))
            second = self.client.get(reverse('assistant:conversations'), {'page': 2})
        self.assertEqual(len(first.context['conversations']), 20)
        self.assertEqual(len(second.context['conversations']), 5)
        self.assertContains(first, 'Page 1 of 2')


class EntryPointTests(ChatViewTestCase):
    def test_top_bar_entry_is_present_while_the_gate_is_on(self):
        response = self.client.get(reverse('accounts:settings'))
        self.assertContains(response, 'id="app-toolbar-assistant"')
        self.assertContains(response, 'id="app-toolbar-assistant-mobile"')
        self.assertContains(response, f'href="{reverse("assistant:conversations")}"')

    def test_top_bar_entry_marks_the_assistant_pages(self):
        with RunnerDouble():
            response = self.client.get(reverse('assistant:conversations'))
        self.assertContains(response, 'id="app-toolbar-assistant" class="app-toolbar-assistant action-link" '
                                      'aria-current="page"')
