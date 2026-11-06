# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Forms of the chat interface: the composer and the rename form."""
from django import forms
from django.utils.translation import gettext_lazy as _

from assistant import markdown

# The question is one chat turn. The provider contract allows 64 KiB for a
# turn; this limit keeps one question well below it in every encoding.
MAX_QUESTION_CHARS = 4000
TITLE_CHARS = 120


class ComposerForm(forms.Form):
    """One question for Tuxedo."""

    text = forms.CharField(
        label=_('Your question'), max_length=MAX_QUESTION_CHARS, strip=True,
        error_messages={'required': _('Enter a question.')},
        widget=forms.Textarea(attrs={'rows': 3, 'autocomplete': 'off', 'spellcheck': 'true',
                                     'data-assistant-question': ''}),
        help_text=_('Tuxedo reads your records and never changes them. Press Ctrl+Enter to send.'),
    )

    def clean_text(self):
        value = markdown.clean_text(self.cleaned_data.get('text')).strip()
        if not value:
            raise forms.ValidationError(_('Enter a question.'))
        return value


class RenameForm(forms.Form):
    """A new title for one conversation."""

    title = forms.CharField(
        label=_('Conversation title'), max_length=TITLE_CHARS, strip=True,
        error_messages={'required': _('Enter a title.')},
        widget=forms.TextInput(attrs={'autocomplete': 'off'}),
    )

    def clean_title(self):
        value = ' '.join(markdown.clean_text(self.cleaned_data.get('title')).split())
        if not value:
            raise forms.ValidationError(_('Enter a title.'))
        return value


def title_from_question(text):
    """Return a conversation title made from the first line of a question."""
    line = ' '.join(markdown.clean_text(text).split())
    if len(line) <= 80:
        return line
    return line[:79].rstrip() + '…'
