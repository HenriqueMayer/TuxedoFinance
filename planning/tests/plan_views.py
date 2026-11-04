# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Support for the Plan area view tests (package 4.3a). This module has no test classes."""
import re
from contextlib import contextmanager
from html.parser import HTMLParser

from django.db import connection

__all__ = ['BlockOrder', 'block_order', 'no_writes', 'text_of']

WRITE = re.compile(r'^\s*(INSERT|UPDATE|DELETE)\b', re.IGNORECASE)


@contextmanager
def no_writes(test):
    """Fail ``test`` when the block issues an INSERT, UPDATE or DELETE (the session table excepted)."""
    statements = []

    def record(execute, sql, params, many, context):
        statements.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(record):
        yield statements
    writes = [sql for sql in statements if WRITE.match(sql) and 'django_session' not in sql]
    test.assertEqual(writes, [], 'A GET of the Plan area wrote to the database.')


class BlockOrder(HTMLParser):
    """Collect the ``data-plan-block`` values in document order."""

    def __init__(self):
        super().__init__()
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get('data-plan-block'):
            self.blocks.append(values['data-plan-block'])


def block_order(html):
    parser = BlockOrder()
    parser.feed(html)
    return parser.blocks


def text_of(html):
    """Return the visible text of ``html`` with collapsed white space, for number assertions."""
    text = re.sub(r'<script.*?</script>', ' ', html, flags=re.S)
    text = re.sub(r'<[^>]+>', ' ', text)
    return re.sub(r'\s+', ' ', text).replace('&nbsp;', ' ')
