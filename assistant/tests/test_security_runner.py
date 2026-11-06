# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Security regressions of package 5.5: authorization while a reply streams.

Threat-model row "Conversations: exposure through history or another session":
authorization is checked between chunks, not only between rounds. The tests
use the synthetic adapter; no test contacts a provider.
"""
from unittest import mock

from django.contrib.auth import get_user_model

from assistant import runner
from assistant.models import Conversation, GenerationRun
from assistant.providers.synthetic import SyntheticAdapter, text_turn
from assistant.tests.test_runner import PASSWORD, RunnerTestCase

DELTAS = 40


class StreamingAuthorizationTests(RunnerTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(runner, 'AUTHORIZATION_SECONDS', 0.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stream_and_interrupt(self, interrupt):
        self.adapter(text_turn(*[f'part {index} ' for index in range(DELTAS)]))
        reply = self.reply()
        texts, terminal = 0, None
        for event in runner.stream_reply(reply):
            if event.kind == 'text':
                texts += 1
                if texts == 3:
                    interrupt(reply)
            elif event.kind in ('done', 'error'):
                terminal = event
        return texts, terminal, reply

    def test_a_password_change_stops_the_stream_between_chunks(self):
        def change_password(reply):
            user = get_user_model().objects.get(pk=self.user.pk)
            user.set_password(PASSWORD + '-changed')
            user.save()

        texts, terminal, reply = self.stream_and_interrupt(change_password)
        self.assertEqual((terminal.kind, terminal.code), ('error', 'permission_denied'))
        self.assertLess(texts, DELTAS)
        self.assertEqual(self.run_row(reply).status, GenerationRun.Status.FAILED)

    def test_a_cancel_from_another_process_stops_the_stream_between_chunks(self):
        # Another process changes only the database row; this process's token stays unset.
        def cancel_elsewhere(reply):
            GenerationRun.objects.filter(pk=reply.run_id).update(status=GenerationRun.Status.CANCELLED)

        texts, terminal, reply = self.stream_and_interrupt(cancel_elsewhere)
        self.assertEqual((terminal.kind, terminal.code), ('error', 'cancelled'))
        self.assertLess(texts, DELTAS)

    def test_a_deleted_conversation_stops_the_stream_between_chunks(self):
        def delete(reply):
            Conversation.objects.filter(pk=reply.conversation_id).delete()

        texts, terminal, _reply = self.stream_and_interrupt(delete)
        self.assertEqual(terminal.kind, 'error')
        self.assertLess(texts, DELTAS)
        self.assertFalse(Conversation.objects.filter(pk=self.conversation.pk).exists())

    def test_the_adapter_never_receives_the_key_of_another_provider(self):
        adapter = SyntheticAdapter((text_turn('ok'),))
        patched = mock.patch('assistant.runner.get_adapter', return_value=adapter).start()
        self.addCleanup(mock.patch.stopall)
        list(runner.stream_reply(self.reply()))
        self.assertEqual(patched.call_args.args, ('openai',))
        self.assertEqual(patched.call_args.kwargs['base_url'], '')
