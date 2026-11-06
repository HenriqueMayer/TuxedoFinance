# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Markdown export of one conversation: content, hygiene and access."""
from django.test import TestCase
from django.urls import reverse

from assistant.export import conversation_markdown
from assistant.models import GenerationRun
from assistant.tests.support_chat import (
    READY_SETTINGS, RunnerDouble, conversation_with_reply, legacy_conversation, make_user, ready,
)


@READY_SETTINGS
class ExportTests(TestCase):
    def setUp(self):
        self.owner = make_user('export-owner')
        ready(self.owner)
        self.client.force_login(self.owner)

    def test_export_keeps_messages_and_adds_run_facts(self):
        conversation, _run = conversation_with_reply(
            self.owner, title='Plan # [review]', question='Line one\nLine two',
            reply='```\ncode <b>\n```\n\n**Bold**')
        with RunnerDouble(consulted=(('list_accounts', 'ok'), ('get_forecast', 'timeout'))):
            text = conversation_markdown(conversation)
        self.assertTrue(text.startswith('# Plan \\# \\[review\\]\n\n'))
        self.assertIn('## You\n\nLine one\nLine two\n', text)
        self.assertIn('## Tuxedo\n\n```\ncode <b>\n```\n\n**Bold**\n', text)
        self.assertIn('> Consulted: Accounts, Forecast (timed out)\n>\n> Tokens: 120 in, 30 out', text)

    def test_export_removes_control_and_bidirectional_characters(self):
        conversation, _run = conversation_with_reply(
            self.owner, title='Title‮', question='Pay‮gnp.exe\x07 now', reply='Ok⁦\x1b[31m')
        with RunnerDouble():
            text = conversation_markdown(conversation)
        for character in ('‮', '⁦', '\x07', '\x1b'):
            self.assertNotIn(character, text)
        self.assertIn('Paygnp.exe now', text)

    def test_failed_run_without_reply_has_its_note(self):
        conversation, _run = conversation_with_reply(self.owner, reply='', status=GenerationRun.Status.FAILED,
                                                     error_code='unauthorized')
        with RunnerDouble():
            text = conversation_markdown(conversation)
        self.assertIn('> The provider refused your API key.', text)

    def test_legacy_conversation_exports_without_v2_facts(self):
        conversation = legacy_conversation(self.owner)
        with RunnerDouble():
            text = conversation_markdown(conversation)
        self.assertIn('Old question', text)
        self.assertIn('Old answer', text)
        self.assertNotIn('Consulted', text)

    def test_download_is_a_private_post_of_the_owner(self):
        conversation, _run = conversation_with_reply(self.owner)
        url = reverse('assistant:export', args=[conversation.pk])
        with RunnerDouble():
            self.assertEqual(self.client.get(url).status_code, 405)
            response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/markdown; charset=utf-8')
        self.assertEqual(response['Content-Disposition'],
                         f'attachment; filename="tuxedo-conversation-{conversation.pk}.md"')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertIn('How much can I spend?', response.content.decode())
        other = make_user('export-other')
        self.client.force_login(other)
        self.assertEqual(self.client.post(url).status_code, 404)
