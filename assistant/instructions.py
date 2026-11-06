# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Persona version 7 and its capability section (docs/v2/assistant.md#persona-and-instructions).

The capability section lists only the tools that the reply sends, so the
instructions never claim a tool that the data scope of the user removed. The
text goes to the provider and is not translated: the reply language is a
separate instruction, taken from the interface language (A15).
"""
from assistant.prompts import INSTRUCTIONS_VERSION, load_instructions

LANGUAGE_LINES = {
    'en': 'Reply in English, the interface language of the user, unless the user asks for another language.',
    'pt-br': 'Reply in Brazilian Portuguese, the interface language of the user, unless the user asks '
             'for another language.',
}

NO_TOOLS = ('No tool that reads the user\'s records is enabled for this reply: the user excluded these '
            'data areas. Do not state any figure about the user\'s finances. Explain that the Assistant '
            'settings page controls the data areas.')


def capability_section(tools):
    """Return the capability text for ``tools`` (a sequence of ``assistant.tools.Tool``)."""
    if not tools:
        return NO_TOOLS
    lines = ['These tools read the authenticated user\'s own records. They never change data. '
             'Use them instead of asking the user for figures that they can read:']
    lines.extend(f'- {tool.name}: {tool.capability}.' for tool in tools)
    return '\n'.join(lines)


def build_instructions(tools, *, language, today):
    """Return the instructions of one reply.

    - ``tools``: the enabled tools of the reply, in registry order.
    - ``language``: ``'en'`` or ``'pt-br'``.
    - ``today``: the financial date (``core.clock.today()``).
    """
    if language not in LANGUAGE_LINES:
        raise ValueError('Unsupported reply language.')
    text = load_instructions(INSTRUCTIONS_VERSION)
    return (text.replace('<<LANGUAGE>>', LANGUAGE_LINES[language])
            .replace('<<TODAY>>', today.isoformat())
            .replace('<<CAPABILITIES>>', capability_section(tools)))
