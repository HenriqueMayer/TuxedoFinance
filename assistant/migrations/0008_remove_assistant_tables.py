# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Drop every assistant table. The product assistant is removed.

This permanently deletes stored conversations, settings and encrypted keys of
an existing installation; a reverse migration recreates only empty tables.
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('assistant', '0007_assistant_settings_credential_tool_invocation'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='actionproposal',
            name='assistant_action_request_unique',
        ),
        migrations.RemoveField(
            model_name='assistantsettings',
            name='user',
        ),
        migrations.RemoveIndex(
            model_name='authorizationattempt',
            name='assistant_attempt_owner_expiry',
        ),
        migrations.RemoveField(
            model_name='conversation',
            name='user',
        ),
        migrations.RemoveField(
            model_name='message',
            name='conversation',
        ),
        migrations.RemoveConstraint(
            model_name='generationrun',
            name='assistant_one_running_generation',
        ),
        migrations.RemoveConstraint(
            model_name='providerconnection',
            name='assistant_unique_user_identity',
        ),
        migrations.RemoveConstraint(
            model_name='providerconnection',
            name='assistant_single_active_connection',
        ),
        migrations.RemoveConstraint(
            model_name='providercredential',
            name='assistant_one_credential_per_provider',
        ),
        migrations.RemoveConstraint(
            model_name='toolinvocation',
            name='assistant_tool_sequence_unique',
        ),
        migrations.RemoveField(
            model_name='actionproposal',
            name='conversation',
        ),
        migrations.RemoveField(
            model_name='actionproposal',
            name='generation_run',
        ),
        migrations.RemoveField(
            model_name='actionproposal',
            name='message',
        ),
        migrations.DeleteModel(
            name='AssistantSettings',
        ),
        migrations.RemoveField(
            model_name='authorizationattempt',
            name='connection',
        ),
        migrations.RemoveField(
            model_name='authorizationattempt',
            name='user',
        ),
        migrations.RemoveField(
            model_name='generationrun',
            name='connection',
        ),
        migrations.RemoveField(
            model_name='generationrun',
            name='conversation',
        ),
        migrations.RemoveField(
            model_name='generationrun',
            name='credential',
        ),
        migrations.RemoveField(
            model_name='generationrun',
            name='input_message',
        ),
        migrations.RemoveField(
            model_name='generationrun',
            name='output_message',
        ),
        migrations.RemoveField(
            model_name='providerconnection',
            name='user',
        ),
        migrations.RemoveField(
            model_name='providercredential',
            name='owner',
        ),
        migrations.RemoveField(
            model_name='toolinvocation',
            name='run',
        ),
        migrations.DeleteModel(
            name='ActionProposal',
        ),
        migrations.DeleteModel(
            name='AuthorizationAttempt',
        ),
        migrations.DeleteModel(
            name='Conversation',
        ),
        migrations.DeleteModel(
            name='Message',
        ),
        migrations.DeleteModel(
            name='ProviderConnection',
        ),
        migrations.DeleteModel(
            name='ProviderCredential',
        ),
        migrations.DeleteModel(
            name='GenerationRun',
        ),
        migrations.DeleteModel(
            name='ToolInvocation',
        ),
    ]
