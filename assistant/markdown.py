# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Safe Markdown renderer for assistant replies (docs/v2/assistant.md).

The renderer converts a bounded subset of Markdown into HTML on the server. It
is not an HTML sanitizer: it never copies markup from the source. Every source
character reaches the output through ``django.utils.html.escape``, and only the
element names of this module are written as markup.

Rules:

* Supported blocks: paragraphs, headings (rendered two levels lower, from h3),
  thematic breaks, block quotes (three levels at most), bulleted and numbered
  lists, fenced code and pipe tables. Supported inline forms: code, strong,
  emphasis and strikethrough.
* Links and images are inert. A link ``[label](url)`` and an image
  ``![alt](url)`` become the visible text ``label (url)``. No ``href`` and no
  ``src`` is written, so a reply cannot start a request or open a page. This
  also keeps an invented source from looking like a checked reference.
* Control characters (except line feed and tab) and the bidirectional
  formatting characters are removed before parsing, so text cannot hide or
  reorder what the user reads.
* Input above ``MAX_SOURCE_CHARS`` characters is cut.

The port follows the client renderer of version 1
(``static/js/assistant-markdown.js`` at commit 7d09d22), without its reference
footer, which belonged to the removed context references.
"""
from bisect import bisect_left
import re

from django.utils.html import escape
from django.utils.safestring import mark_safe

MAX_SOURCE_CHARS = 70_000
MAX_INLINE_DEPTH = 6
MAX_QUOTE_DEPTH = 3
MAX_TABLE_COLUMNS = 20

# C0 controls except tab and line feed, DEL, C1 controls, and the Unicode
# bidirectional marks, embeddings, overrides and isolates.
_UNSAFE = re.compile(
    '[\x00-\x08\x0b-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]')

_ESCAPED = re.compile(r'\\([\\`*_{}\[\]()#+\-.!>|~])')
# The inline forms follow these patterns. ``_inline`` matches them by hand
# with positions collected once, because a regular expression search from each
# opening delimiter to the end of the line takes quadratic time (finding S-4):
#   code       `([^`\n]+)`
#   strong     (\*\*|__)(?=\S)([^\n]*?\S)\1
#   emphasis   (\*|_)(?=\S)([^\n]*?\S)\1
#   strike     ~~(?=\S)([^\n]*?\S)~~
#   link       !?\[([^\]\n]*)\]\(([^)\n]*)\)
_NONSPACE = re.compile(r'\S')
_SPECIAL = re.compile(r'[\\`*_!\[~]')

_LIST = re.compile(r'^\s{0,3}(?:([-+*])|\d{1,9}[.)])\s+(.+)$')
_FENCE = re.compile(r'^\s{0,3}(`{3,}|~{3,})[^`]*$')
# The start of a heading. ``_heading`` finds the text without the pattern
# ``(.+?)(?:\s+#+)?\s*$``, which takes quadratic time on a long run of spaces.
_HEADING_START = re.compile(r'^\s{0,3}(#{1,6})(\s+)')
_SPACE = re.compile(r'\s')
_RULE = re.compile(r'^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$')
_QUOTE = re.compile(r'^\s{0,3}>\s?')
_DIVIDER_CELL = re.compile(r'^:?-{3,}:?$')


def clean_text(value):
    """Return ``value`` as text without control and bidirectional characters."""
    text = str(value or '').replace('\r\n', '\n').replace('\r', '\n')
    return _UNSAFE.sub('', text)


class _Positions:
    """The sorted positions of one pattern in one text, collected once.

    ``at_or_after`` answers with a binary search, and ``len(text)`` when no
    position follows. The inline parser therefore never searches the rest of
    a line again for each opening delimiter (finding S-4).
    """

    def __init__(self, text, pattern):
        self.text, self.pattern, self.size = text, pattern, len(text)
        self.positions = None

    def at_or_after(self, position):
        if self.positions is None:
            # Collected on the first question only: most short runs never ask.
            self.positions = [match.start() for match in self.pattern.finditer(self.text)]
        index = bisect_left(self.positions, position)
        return self.positions[index] if index < len(self.positions) else self.size


_CHARACTER_PATTERNS = {character: re.compile(re.escape(character)) for character in '\n`])'}
_CLOSER_PATTERNS = {marker: re.compile(r'(?<=\S)(?=' + re.escape(marker) + ')')
                    for marker in ('**', '__', '*', '_', '~~')}


def _character(text, character):
    return _Positions(text, _CHARACTER_PATTERNS[character])


def _closers(text, marker):
    """Return the positions where ``marker`` follows a character that is not white space.

    A zero-width pattern finds overlapping positions too, for example both
    closing positions in "a***". This is the closing rule of ``(?=\\S)([^\\n]*?\\S)marker``.
    """
    return _Positions(text, _CLOSER_PATTERNS[marker])


def _delimited(value, start, marker, closers, newlines):
    """Return ``(inner start, inner end, end)`` of ``marker``-delimited text at ``start``, or None.

    This is the match of ``marker(?=\\S)([^\\n]*?\\S)marker``: the inner text is
    not empty, starts and ends with a character that is not white space, and
    the closing marker is the first one that qualifies.
    """
    inner = start + len(marker)
    if not value.startswith(marker, start) or not _NONSPACE.match(value, inner):
        return None
    closing = closers.at_or_after(inner + 1)
    if closing >= len(value) or newlines.at_or_after(inner) < closing:
        return None
    return inner, closing, closing + len(marker)


def _inline(value, depth=0):
    """Return escaped HTML for one run of inline Markdown.

    Time is linear in the length of ``value`` for each nesting level: a
    position is never parsed twice, and every closing delimiter is found with
    a binary search in positions collected once (``_Positions``) instead of a
    search to the end of the line for each opening delimiter. Nesting is
    limited to ``MAX_INLINE_DEPTH`` levels.
    """
    if depth >= MAX_INLINE_DEPTH or not _SPECIAL.search(value):
        return escape(value)
    parts = []
    plain = []
    size = len(value)
    newlines = _character(value, '\n')
    backticks = _character(value, '`')
    brackets = _character(value, ']')
    parentheses = _character(value, ')')
    closers = {marker: _closers(value, marker) for marker in ('**', '__', '*', '_', '~~')}
    index = 0

    def flanked(found, marker):
        # An underscore inside a word is text, as in "get_overview".
        if found is None or marker[0] != '_':
            return found
        before = value[index - 1] if index else ''
        after = value[found[2]:found[2] + 1]
        return None if before.isalnum() or after.isalnum() else found

    def strong_or_emphasis():
        character = value[index]
        if character not in '*_':
            return None
        for marker, tag in ((character * 2, 'strong'), (character, 'em')):
            found = flanked(_delimited(value, index, marker, closers[marker], newlines), marker)
            if found is not None:
                return tag, found
        return None

    def emit(markup):
        # Plain text is escaped once per run, not once per character.
        if plain:
            parts.append(escape(''.join(plain)))
            plain.clear()
        parts.append(markup)

    while index < size:
        character = value[index]
        if character == '\\' and (match := _ESCAPED.match(value, index)):
            plain.append(match.group(1))
            index = match.end()
            continue
        if character == '`':
            closing = backticks.at_or_after(index + 1)
            if closing < size and closing > index + 1 and newlines.at_or_after(index) > closing:
                emit('<code>' + escape(value[index + 1:closing]) + '</code>')
                index = closing + 1
                continue
        elif (found := strong_or_emphasis()) is not None:
            tag, (inner, closing, end) = found
            emit(f'<{tag}>' + _inline(value[inner:closing], depth + 1) + f'</{tag}>')
            index = end
            continue
        elif character == '~' and (found := _delimited(value, index, '~~', closers['~~'], newlines)):
            inner, closing, end = found
            emit('<del>' + _inline(value[inner:closing], depth + 1) + '</del>')
            index = end
            continue
        elif character in '![' and (end := _link_end(value, index, brackets, parentheses, newlines)):
            # Inert: the destination stays visible as text, never as a target.
            label_start = index + (2 if character == '!' else 1)
            label_end = brackets.at_or_after(label_start)
            label, target = value[label_start:label_end], value[label_end + 2:end - 1].strip()
            emit(_inline(label, depth + 1) + (escape(f' ({target})') if target else ''))
            index = end
            continue
        following = _SPECIAL.search(value, index + 1)
        length = (following.start() if following else size) - index
        plain.append(value[index:index + length])
        index += length
    emit('')
    return ''.join(parts)


def _link_end(value, start, brackets, parentheses, newlines):
    """Return the end of ``!?\\[label\\](target)`` at ``start``, or 0.

    The label holds no ``]`` and the target no ``)``, as in the link pattern above.
    """
    label_start = start + 1
    if value[start] == '!':
        if not value.startswith('[', label_start):
            return 0
        label_start += 1
    elif value[start] != '[':
        return 0
    label_end = brackets.at_or_after(label_start)
    if label_end + 1 >= len(value) or value[label_end + 1] != '(':
        return 0
    closing = parentheses.at_or_after(label_end + 2)
    if closing >= len(value) or newlines.at_or_after(label_start) < closing:
        return 0
    return closing + 1


def _without_trailing_space(text):
    """Return ``text`` without white space at its end, as ``\\s*$`` defines it, in linear time."""
    end = len(text)
    while end and _SPACE.match(text, end - 1):
        end -= 1
    return text[:end]


def _heading(line):
    """Return ``(level marker, text)`` of an ATX heading line, or None.

    The result is the match of ``^\\s{0,3}(#{1,6})\\s+(.+?)(?:\\s+#+)?\\s*$``:
    the text is the shortest one that leaves only an optional closing
    sequence of ``#`` and white space. It is computed from the end of the line
    in linear time (finding S-4).
    """
    match = _HEADING_START.match(line)
    if not match:
        return None
    rest = line[match.end():]
    if not rest:
        # Only white space follows the marker: the lazy text takes one white
        # space character when the run has two or more of them.
        return (match.group(1), match.group(2)[-1]) if len(match.group(2)) > 1 else None
    text = _without_trailing_space(rest)
    hashes = text.rstrip('#')
    before = _without_trailing_space(hashes)
    if len(hashes) < len(text) and len(before) < len(hashes) and before:
        # A closing sequence: white space, then "#" characters, then white space.
        text = before
    return match.group(1), text


def _cells(line):
    trimmed = line.strip()
    if trimmed.startswith('|'):
        trimmed = trimmed[1:]
    if trimmed.endswith('|') and not trimmed.endswith('\\|'):
        trimmed = trimmed[:-1]
    return [cell.strip() for cell in re.split(r'(?<!\\)\|', trimmed)]


def _divider(line):
    return '|' in line and all(_DIVIDER_CELL.match(cell) for cell in _cells(line))


def _paragraph_lines(lines):
    return '<br>\n'.join(_inline(line.strip()) for line in lines)


def _blocks(text, depth=0):
    lines = text.split('\n')
    output = []
    index = 0

    def special(position):
        line = lines[position]
        return bool(_FENCE.match(line) or _heading(line) or _RULE.match(line)
                    or _LIST.match(line) or _QUOTE.match(line)
                    or (position + 1 < len(lines) and '|' in line and _divider(lines[position + 1])))

    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if (match := _FENCE.match(line)):
            marker = match.group(1)
            closing = re.compile(r'^\s{0,3}' + re.escape(marker[0]) + '{' + str(len(marker)) + r',}\s*$')
            code = []
            index += 1
            while index < len(lines) and not closing.match(lines[index]):
                code.append(lines[index])
                index += 1
            index += 1
            output.append('<pre><code>' + escape('\n'.join(code)) + '</code></pre>')
        elif (heading := _heading(line)):
            level = min(6, len(heading[0]) + 2)
            output.append(f'<h{level}>' + _inline(heading[1]) + f'</h{level}>')
            index += 1
        elif _RULE.match(line):
            output.append('<hr>')
            index += 1
        elif _QUOTE.match(line) and depth < MAX_QUOTE_DEPTH:
            quote = []
            while index < len(lines) and _QUOTE.match(lines[index]):
                quote.append(_QUOTE.sub('', lines[index], count=1))
                index += 1
            output.append('<blockquote>' + _blocks('\n'.join(quote), depth + 1) + '</blockquote>')
        elif (match := _LIST.match(line)):
            unordered = bool(match.group(1))
            items = []
            while index < len(lines):
                item = _LIST.match(lines[index])
                if not item or bool(item.group(1)) != unordered:
                    break
                items.append('<li>' + _inline(item.group(2)) + '</li>')
                index += 1
            tag = 'ul' if unordered else 'ol'
            output.append(f'<{tag}>' + ''.join(items) + f'</{tag}>')
        elif (index + 1 < len(lines) and '|' in line and _divider(lines[index + 1])
              and len(_cells(line)) <= MAX_TABLE_COLUMNS):
            header = _cells(line)
            index += 2
            rows = []
            while index < len(lines) and lines[index].strip() and '|' in lines[index]:
                row = _cells(lines[index])
                index += 1
                rows.append('<tr>' + ''.join(
                    '<td>' + _inline(row[column] if column < len(row) else '') + '</td>'
                    for column in range(len(header))) + '</tr>')
            head = '<tr>' + ''.join('<th scope="col">' + _inline(cell) + '</th>' for cell in header) + '</tr>'
            # A wide table scrolls inside its own focusable region, so the
            # page keeps its width and a keyboard user can scroll the table.
            output.append('<div class="assistant-markdown-table" tabindex="0"><table><thead>' + head
                          + '</thead><tbody>' + ''.join(rows) + '</tbody></table></div>')
        else:
            paragraph = [line]
            index += 1
            while index < len(lines) and lines[index].strip() and not special(index):
                paragraph.append(lines[index])
                index += 1
            output.append('<p>' + _paragraph_lines(paragraph) + '</p>')
    return ''.join(output)


# Characters that the export escapes with a backslash, so that no link,
# image, reference definition or autolink remains. "<" becomes "&lt;" instead,
# because a viewer may show raw HTML that follows a backslash.
_EXPORT_ESCAPES = {'\\': '\\\\', '[': '\\[', ']': '\\]', '@': '\\@', '<': '&lt;'}
# A URL scheme separator and a "www." start become text, so a viewer does
# not turn them into an autolink.
_EXPORT_AUTOLINK = re.compile(r'(?i)(://|\bwww\.)')
# A fence in the first column; a backtick fence has no backtick in its info text.
_EXPORT_FENCE = re.compile(r'^(`{3,}(?=[^`]*$)|~{3,})')


def _link_free_line(line):
    """Return ``line`` with each ``[label](url)`` and ``![alt](url)`` as ``label (url)``."""
    parts = []
    brackets, parentheses, newlines = _character(line, ']'), _character(line, ')'), _character(line, '\n')
    index = 0
    for opener in re.finditer(r'!?\[', line):
        start = opener.start()
        if start < index:
            continue
        end = _link_end(line, start, brackets, parentheses, newlines)
        if not end:
            continue
        label_start = opener.end()
        label_end = brackets.at_or_after(label_start)
        target = line[label_end + 2:end - 1].strip()
        parts.append(line[index:start] + line[label_start:label_end] + (f' ({target})' if target else ''))
        index = end
    parts.append(line[index:])
    return ''.join(parts)


def inert_markdown(value):
    """Return Markdown source that a Markdown viewer shows as text only (export rule).

    The export (``assistant.export``) applies the rule of ``render`` to a file
    that another program opens: links and images become the visible text
    ``label (url)``; the remaining brackets, backslashes and "@" are escaped,
    so no reference link, image or e-mail autolink remains; "<" becomes
    "&lt;", so no raw HTML or "<url>" autolink remains; and "://" and "www."
    are written as ``:\\/\\/`` and ``www\\.``, so no bare URL becomes a link.
    Emphasis, lists, tables and code keep their Markdown form.

    Security rule: the lines of a fenced code block stay unchanged, because a
    CommonMark viewer shows them as text. Only a fence that starts in the
    first column opens a block, and it closes by the CommonMark rule (the same
    character, at least as long, at most three spaces of indentation). A fence
    that a viewer opens inside a list or quote ends with that container, so
    every line that this function leaves unchanged is code for the viewer as
    well. Inline code is escaped like other text, because its limits depend
    on backslashes. Time is linear in the length of ``value``.
    """
    lines = []
    closing = None
    for line in clean_text(value).split('\n'):
        if closing is not None:
            lines.append(line)
            if closing.match(line):
                closing = None
            continue
        opening = _EXPORT_FENCE.match(line)
        if opening:
            marker = opening.group(1)
            closing = re.compile(r'^ {0,3}' + re.escape(marker[0]) + '{' + str(len(marker)) + r',}[ \t]*$')
            lines.append(marker + _inert_line(line[len(marker):]))
            continue
        lines.append(_inert_line(line))
    return '\n'.join(lines)


def _inert_line(line):
    line = ''.join(_EXPORT_ESCAPES.get(character, character) for character in _link_free_line(line))
    return _EXPORT_AUTOLINK.sub(lambda match: match.group(1).replace('/', '\\/').replace('.', '\\.'), line)


def render(value):
    """Return safe HTML for the Markdown text ``value``."""
    return mark_safe(_blocks(clean_text(value)[:MAX_SOURCE_CHARS]))
