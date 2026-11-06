# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Assistant storage of 2.0.0 (package 5.1, docs/v2/assistant.md).

Additive only: migrations 0001-0006 stay untouched and no existing column
changes. ``GenerationRun`` gets the credential, provider, instructions version,
token usage and stop reason of a v2 run. ``AssistantSettings`` (with the
probe slot and probe tokens of the settings page), ``ProviderCredential`` and
``ToolInvocation`` are new. Every new row belongs to
one user and is deleted with that user.
"""

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('assistant', '0006_actionproposal'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='generationrun',
            name='input_tokens',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='generationrun',
            name='instructions_version',
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='generationrun',
            name='output_tokens',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='generationrun',
            name='provider',
            field=models.CharField(blank=True, default='', max_length=20),
        ),
        migrations.AddField(
            model_name='generationrun',
            name='stop_reason',
            field=models.CharField(blank=True, default='', max_length=16),
        ),
        migrations.CreateModel(
            name='AssistantSettings',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('enabled', models.BooleanField(default=False)),
                ('provider', models.CharField(blank=True, default='', max_length=20)),
                ('base_url', models.CharField(blank=True, default='', max_length=255)),
                ('model', models.CharField(blank=True, default='', max_length=160)),
                ('reasoning_effort', models.CharField(blank=True, default='', max_length=12)),
                ('temperature', models.DecimalField(blank=True, decimal_places=2, max_digits=3, null=True)),
                ('max_output_tokens', models.PositiveIntegerField(blank=True, null=True)),
                ('monthly_tokens', models.PositiveIntegerField(blank=True, null=True)),
                ('include_notes', models.BooleanField(default=False)),
                ('excluded_areas', models.JSONField(blank=True, default=list)),
                ('privacy_notice_version', models.PositiveSmallIntegerField(default=0)),
                ('privacy_acknowledged_at', models.DateTimeField(blank=True, null=True)),
                ('probe_started_at', models.DateTimeField(blank=True, null=True)),
                ('probe_month', models.DateField(blank=True, null=True)),
                ('probe_tokens', models.PositiveIntegerField(default=0)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='assistant_settings', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'assistant settings',
                'verbose_name_plural': 'assistant settings',
            },
        ),
        migrations.CreateModel(
            name='ProviderCredential',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('provider', models.CharField(max_length=20)),
                ('key_id', models.CharField(max_length=64)),
                ('ciphertext', models.BinaryField()),
                ('last_four', models.CharField(blank=True, default='', max_length=4)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='assistant_credentials', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['provider', 'pk'],
            },
        ),
        migrations.AddField(
            model_name='generationrun',
            name='credential',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='generation_runs', to='assistant.providercredential'),
        ),
        migrations.CreateModel(
            name='ToolInvocation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('sequence', models.PositiveSmallIntegerField()),
                ('tool', models.CharField(max_length=64)),
                ('arguments', models.TextField(blank=True, default='')),
                ('arguments_truncated', models.BooleanField(default=False)),
                ('status', models.CharField(choices=[('ok', 'Answered'), ('error', 'Failed'), ('refused', 'Refused'), ('timeout', 'Timed out')], default='ok', max_length=8)),
                ('error_code', models.CharField(blank=True, default='', max_length=40)),
                ('row_count', models.PositiveIntegerField(default=0)),
                ('result_bytes', models.PositiveIntegerField(default=0)),
                ('duration_ms', models.PositiveIntegerField(default=0)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('run', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tool_invocations', to='assistant.generationrun')),
            ],
            options={
                'ordering': ['run', 'sequence'],
            },
        ),
        migrations.AddConstraint(
            model_name='providercredential',
            constraint=models.UniqueConstraint(fields=('owner', 'provider'), name='assistant_one_credential_per_provider'),
        ),
        migrations.AddConstraint(
            model_name='toolinvocation',
            constraint=models.UniqueConstraint(fields=('run', 'sequence'), name='assistant_tool_sequence_unique'),
        ),
    ]
