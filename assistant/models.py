# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Historical storage compatibility for the removed assistant.

Keep model names, fields and relations aligned with the six retained migrations.
The application exposes no assistant routes, provider or credential access. The
relations remain registered so an explicit user deletion can collect its legacy
rows instead of failing on database foreign keys unknown to Django.
"""
import uuid

from django.conf import settings
from django.db import models


class Conversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='assistant_conversations')
    title = models.CharField(max_length=120, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-pk']


class Message(models.Model):
    class Role(models.TextChoices):
        USER = 'user', 'User'
        ASSISTANT = 'assistant', 'Assistant'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    role = models.CharField(max_length=12, choices=Role.choices)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']


class ProviderConnection(models.Model):
    """Historical connection metadata; this model cannot access a vault."""

    class Status(models.TextChoices):
        READY = 'ready', 'Account authorized'
        IDENTITY_ONLY = 'identity_only', 'Identity only'
        RECONNECT = 'reconnect', 'Reconnect required'
        DISCONNECTED = 'disconnected', 'Disconnected'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='assistant_connections')
    provider = models.CharField(max_length=20, default='openai', editable=False)
    issuer = models.CharField(max_length=255)
    subject = models.CharField(max_length=255)
    client_id = models.CharField(max_length=255)
    email = models.EmailField(blank=True, default='')
    scopes = models.JSONField(default=list)
    expires_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IDENTITY_ONLY)
    is_active = models.BooleanField(default=False)
    last_model_slug = models.CharField(max_length=160, blank=True, default='')
    last_reasoning_effort = models.CharField(max_length=12, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_active', '-updated_at', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['user', 'client_id', 'issuer', 'subject'],
                                    name='assistant_unique_user_identity'),
            models.UniqueConstraint(fields=['user'], condition=models.Q(is_active=True),
                                    name='assistant_single_active_connection'),
        ]


class AuthorizationAttempt(models.Model):
    """Historical authorization-attempt metadata; no handoff remains active."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        EXCHANGING = 'exchanging', 'Exchanging'
        VERIFIED = 'verified', 'Awaiting confirmation'
        FINISHING = 'finishing', 'Finishing'
        COMPLETE = 'complete', 'Complete'
        FAILED = 'failed', 'Failed'
        EXPIRED = 'expired', 'Expired'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='assistant_authorization_attempts')
    session_digest = models.CharField(max_length=64)
    state_digest = models.CharField(max_length=64, unique=True)
    vault_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    connection = models.ForeignKey(ProviderConnection, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='authorization_attempts')
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    error_code = models.CharField(max_length=40, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', 'pk']
        indexes = [models.Index(fields=['user', 'expires_at'], name='assistant_attempt_owner_expiry')]


class GenerationRun(models.Model):
    """Historical generation metadata; no runner remains in the application."""

    class Status(models.TextChoices):
        RUNNING = 'running', 'Running'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='generation_runs')
    connection = models.ForeignKey(ProviderConnection, on_delete=models.SET_NULL, null=True,
                                   related_name='generation_runs')
    model_slug = models.CharField(max_length=160)
    reasoning_effort = models.CharField(max_length=12, blank=True, default='')
    input_message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name='generation_inputs')
    output_message = models.OneToOneField(Message, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='generation_result')
    session_digest = models.CharField(max_length=64)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.RUNNING)
    error_code = models.CharField(max_length=40, blank=True, default='')
    context_references = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at', 'pk']
        constraints = [models.UniqueConstraint(
            fields=['conversation'], condition=models.Q(status='running'), name='assistant_one_running_generation')]


class ActionProposal(models.Model):
    """Historical proposal metadata; no action executor remains available."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Awaiting confirmation'
        EXECUTING = 'executing', 'Executing'
        EXECUTED = 'executed', 'Executed'
        CANCELLED = 'cancelled', 'Cancelled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE,
                                     related_name='action_proposals')
    message = models.ForeignKey(Message, on_delete=models.SET_NULL, null=True,
                                blank=True, related_name='action_proposals')
    generation_run = models.ForeignKey(GenerationRun, on_delete=models.CASCADE,
                                       null=True, blank=True, related_name='action_proposals')
    request_id = models.UUIDField(default=uuid.uuid4, editable=False)
    session_digest = models.CharField(max_length=64)
    name = models.CharField(max_length=40)
    parameters = models.JSONField(default=dict)
    summary = models.JSONField(default=list)
    dependency_digest = models.CharField(max_length=64)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    result = models.JSONField(default=dict)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at', 'pk']
        constraints = [models.UniqueConstraint(fields=['conversation', 'request_id'],
                                               name='assistant_action_request_unique')]
