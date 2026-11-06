# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Assistant storage (docs/v2/assistant.md).

``Conversation``, ``Message`` and ``GenerationRun`` are the retained tables of
version 1 (assumption A16). ``GenerationRun`` gets nullable fields for the
credential, the provider, the instructions version, the token usage and the
stop reason, and keeps its legacy ``connection`` relation.
``ProviderConnection``, ``AuthorizationAttempt`` and ``ActionProposal`` stay
unused; their relations remain registered so a user deletion collects their
legacy rows. ``AssistantSettings``, ``ProviderCredential`` and
``ToolInvocation`` are the new models of 2.0.0. A user deletion deletes every
row of that user.
"""
from decimal import Decimal
import json
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from assistant import gate
from assistant.providers.base import REASONING_EFFORTS, valid_model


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
    # 2.0.0 fields. A deleted credential keeps its runs: the history of a run
    # must survive the removal of the key that produced it.
    credential = models.ForeignKey('ProviderCredential', on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='generation_runs')
    provider = models.CharField(max_length=20, blank=True, default='')
    instructions_version = models.PositiveSmallIntegerField(default=0)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    stop_reason = models.CharField(max_length=16, blank=True, default='')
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


class AssistantSettings(models.Model):
    """What one user configured for the assistant (decision D6).

    The operator values of ``assistant.gate`` limit these values. A value above
    an installation limit is refused by ``full_clean`` and by the settings
    form, so a lowered installation limit makes an existing row invalid instead
    of silently raising the limit again.
    """

    class Area(models.TextChoices):
        TRANSACTIONS = 'transactions', _('Transactions')
        ACCOUNTS = 'accounts', _('Accounts and balances')
        INVOICES = 'invoices', _('Card invoices')
        PLAN = 'plan', _('Monthly plan')
        GOALS = 'goals', _('Goals')
        INVESTMENTS = 'investments', _('Investments')
        RATES = 'rates', _('Exchange rates')

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='assistant_settings')
    enabled = models.BooleanField(default=False)
    provider = models.CharField(max_length=20, blank=True, default='')
    base_url = models.CharField(max_length=255, blank=True, default='')
    model = models.CharField(max_length=160, blank=True, default='')
    # An empty effort and a null temperature send nothing, so the model default
    # applies. They are not the same as an effort "none" or a temperature 0.
    reasoning_effort = models.CharField(max_length=12, blank=True, default='')
    temperature = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    # Null means the installation value of settings.ASSISTANT_*.
    max_output_tokens = models.PositiveIntegerField(null=True, blank=True)
    monthly_tokens = models.PositiveIntegerField(null=True, blank=True)
    # Transaction notes are not sent unless the user asks for them (A15).
    include_notes = models.BooleanField(default=False)
    excluded_areas = models.JSONField(default=list, blank=True)
    privacy_notice_version = models.PositiveSmallIntegerField(default=0)
    privacy_acknowledged_at = models.DateTimeField(null=True, blank=True)
    # Test connection and Load models of the settings page (finding S-6). A
    # probe holds one of the active slots of the runner while it waits for
    # the provider, and its tokens count toward the monthly limit
    # (assistant.runner.claim_probe and finish_probe).
    probe_started_at = models.DateTimeField(null=True, blank=True)
    probe_month = models.DateField(null=True, blank=True)
    probe_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'assistant settings'
        verbose_name_plural = 'assistant settings'

    def __str__(self):
        return f'assistant settings of user {self.user_id}'

    @classmethod
    def for_user(cls, user):
        """Return the stored settings of ``user``, or an unsaved instance.

        This never writes, so a page load of the settings page issues no INSERT
        (docs/v2/architecture.md, R3). The first save creates the row.
        """
        return cls.objects.filter(user=user).first() or cls(user=user)

    @property
    def privacy_acknowledged(self):
        """Return whether the user acknowledged the current privacy notice."""
        return (self.privacy_notice_version >= gate.PRIVACY_NOTICE_VERSION
                and self.privacy_acknowledged_at is not None)

    @property
    def effective_max_output_tokens(self):
        limit = gate.max_output_tokens()
        return min(self.max_output_tokens or limit, limit)

    @property
    def effective_monthly_tokens(self):
        limit = gate.monthly_tokens()
        return min(self.monthly_tokens or limit, limit)

    def needs_key(self):
        """Return whether this configuration needs a saved API key.

        A compatible endpoint on the operator allowlist can need none, for
        example a local server.
        """
        return gate.provider_needs_key(self.provider)

    def has_usable_key(self, *, credential=None):
        """Return whether a key is available, or none is needed.

        ``credential`` is the stored credential of this provider. The caller
        passes it to avoid a second query.
        """
        if not self.needs_key():
            return gate.endpoint_allowed(self.base_url)
        return credential is not None

    def blocking_reason(self, *, credential=None):
        """Return a stable code that says why this user cannot send, or ''.

        Codes: ``installation_off``, ``disabled``, ``no_provider``,
        ``provider_not_allowed``, ``no_model``, ``no_key``, ``privacy_notice``.
        """
        if not gate.installation_enabled():
            return 'installation_off'
        if not self.enabled:
            return 'disabled'
        if not self.provider:
            return 'no_provider'
        if self.provider not in gate.allowed_providers():
            return 'provider_not_allowed'
        if not self.model:
            return 'no_model'
        if not self.has_usable_key(credential=credential):
            return 'no_key'
        if not self.privacy_acknowledged:
            return 'privacy_notice'
        return ''

    def can_send(self, *, credential=None):
        """Return whether this user may send a question to a provider."""
        return not self.blocking_reason(credential=credential)

    def clean(self):
        """Validate the structure and the installation limits.

        The owner of a saved key is not read here: the settings form checks the
        key, because a missing key is a field error of that form and not a
        broken row.
        """
        errors = {}
        allowed = gate.allowed_providers()
        if self.provider and self.provider not in allowed:
            errors['provider'] = _('This provider is not available in this installation.')
        self.base_url = gate.normalized_endpoint(self.base_url)
        if self.provider == 'compatible':
            if not self.base_url:
                errors['base_url'] = _('A compatible endpoint needs its base URL.')
            elif not gate.endpoint_allowed(self.base_url):
                errors['base_url'] = _('This base URL is not on the operator allowlist.')
        elif self.base_url:
            errors['base_url'] = _('A base URL belongs only to a compatible endpoint.')
        if self.model and not valid_model(self.model):
            errors['model'] = _('Enter a model name of the provider.')
        if self.reasoning_effort and self.reasoning_effort not in REASONING_EFFORTS:
            errors['reasoning_effort'] = _('Choose one of the listed efforts.')
        if self.temperature is not None and not Decimal(0) <= self.temperature <= Decimal(2):
            errors['temperature'] = _('Enter a temperature between 0 and 2.')
        errors.update(self._clean_limits())
        errors.update(self._clean_areas())
        if errors:
            raise ValidationError(errors)

    def _clean_limits(self):
        errors = {}
        for field, limit in (('max_output_tokens', gate.max_output_tokens()),
                             ('monthly_tokens', gate.monthly_tokens())):
            value = getattr(self, field)
            if value is None:
                continue
            if value < 1:
                errors[field] = _('Enter a whole number of tokens above zero.')
            elif value > limit:
                errors[field] = _('This installation allows at most %(limit)s tokens.') % {
                    'limit': limit}
        return errors

    def _clean_areas(self):
        value = self.excluded_areas
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            return {'excluded_areas': _('Choose the areas to exclude.')}
        unknown = [item for item in value if item not in gate.DATA_AREAS]
        if unknown or len(set(value)) != len(value):
            return {'excluded_areas': _('Choose the areas to exclude.')}
        # Store one stable order, so two equal selections compare equal.
        self.excluded_areas = [area for area in gate.DATA_AREAS if area in set(value)]
        return {}


class ProviderCredential(models.Model):
    """One encrypted API key of one owner and provider.

    The table holds no plaintext field. ``assistant.credentials`` is the only
    module that encrypts or decrypts ``ciphertext``; the key material is the
    file at ``settings.ASSISTANT_KEY_FILE`` (``assistant.keys``).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name='assistant_credentials')
    provider = models.CharField(max_length=20)
    key_id = models.CharField(max_length=64)
    ciphertext = models.BinaryField()
    # The last four characters are a hint that identifies the saved key for its
    # owner. The page shows them; they are not key material by themselves.
    last_four = models.CharField(max_length=4, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['provider', 'pk']
        constraints = [models.UniqueConstraint(fields=['owner', 'provider'],
                                               name='assistant_one_credential_per_provider')]

    def __str__(self):
        # Never include ciphertext, the key id or the hint: a model text reaches
        # logs, admin pages and error pages.
        return f'{self.provider} credential'


class ToolInvocation(models.Model):
    """Audit record of one tool call of one run (docs/v2/assistant.md, Audit).

    Creation contract for the run orchestrator (package 5.3): one row for each
    dispatched call, in order, with ``sequence`` starting at 1 inside its run.
    Write the row after the call ends, also for a refused, failed or timed-out
    call. ``arguments`` holds the normalized arguments of the call, truncated to
    ``ARGUMENT_LIMIT`` bytes with ``arguments_truncated`` set. The row never
    holds a tool result: ``row_count`` and ``result_bytes`` describe its size
    only. ``ToolInvocation.record`` applies this contract.
    """

    class Status(models.TextChoices):
        OK = 'ok', _('Answered')
        ERROR = 'error', _('Failed')
        REFUSED = 'refused', _('Refused')
        TIMEOUT = 'timeout', _('Timed out')

    ARGUMENT_LIMIT = 2048

    run = models.ForeignKey(GenerationRun, on_delete=models.CASCADE,
                            related_name='tool_invocations')
    sequence = models.PositiveSmallIntegerField()
    tool = models.CharField(max_length=64)
    arguments = models.TextField(blank=True, default='')
    arguments_truncated = models.BooleanField(default=False)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OK)
    error_code = models.CharField(max_length=40, blank=True, default='')
    row_count = models.PositiveIntegerField(default=0)
    result_bytes = models.PositiveIntegerField(default=0)
    duration_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['run', 'sequence']
        constraints = [models.UniqueConstraint(fields=['run', 'sequence'],
                                               name='assistant_tool_sequence_unique')]

    def __str__(self):
        return f'{self.tool} #{self.sequence}'

    @classmethod
    def normalize_arguments(cls, arguments):
        """Return ``(text, truncated)`` for the arguments of one call.

        A mapping becomes compact JSON with sorted keys, so two equal calls
        produce one text. Anything else becomes its text form. The result is cut
        at ``ARGUMENT_LIMIT`` bytes on a character boundary.
        """
        if isinstance(arguments, dict):
            try:
                text = json.dumps(arguments, ensure_ascii=False, allow_nan=False,
                                  sort_keys=True, separators=(',', ':'))
            except (TypeError, ValueError, RecursionError):
                text = ''
        else:
            text = arguments if isinstance(arguments, str) else ''
        encoded = text.encode('utf-8')
        if len(encoded) <= cls.ARGUMENT_LIMIT:
            return text, False
        return encoded[:cls.ARGUMENT_LIMIT].decode('utf-8', 'ignore'), True

    @classmethod
    def record(cls, *, run, sequence, tool, arguments=None, status=Status.OK,
               error_code='', row_count=0, result_bytes=0, duration_ms=0):
        """Create one audit row. The caller never passes a tool result."""
        text, truncated = cls.normalize_arguments(arguments)
        return cls.objects.create(
            run=run, sequence=sequence, tool=tool, arguments=text,
            arguments_truncated=truncated, status=status, error_code=error_code,
            row_count=row_count, result_bytes=result_bytes, duration_ms=duration_ms,
        )
