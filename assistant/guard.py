# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Runtime write guard of the assistant tools (docs/v2/assistant.md#safety-controls).

While a tool runs, ``read_only()`` refuses every database statement that is
not a plain SELECT, on every database connection of the process thread. It has
two layers:

1. An execute wrapper (``BaseDatabaseWrapper.execute_wrapper``, verified in the
   Django 6.0.8 source) sees each statement that goes through a Django cursor,
   including the ``BEGIN`` and ``SAVEPOINT`` statements of ``transaction.atomic``.
   The wrapper raises ``WriteRefused`` before the statement reaches the
   database.
2. On SQLite, the guard also sets ``PRAGMA query_only = ON`` on the open
   DB-API connection, through the raw connection so that the wrapper does not
   see it. SQLite itself then refuses a write that does not go through a
   Django cursor. The guard sets the previous value again when it ends.

Limits: a connection that another thread opens is not guarded, and the tools
start no threads. A statement that a tool sends through
``connection.connection`` bypasses layer 1, and layer 2 stops a write on
SQLite only.
"""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass

from django.db import connections


class WriteRefused(Exception):
    """A tool sent a database statement other than a plain SELECT.

    The message is constant: it never contains the statement or its
    parameters, which can hold record text.
    """

    code = 'write_refused'

    def __init__(self):
        super().__init__('A tool tried to send a statement other than SELECT.')


@dataclass
class GuardState:
    """What the guard saw while it was active.

    ``refused`` stays True after a refusal, also when the tool catches the
    exception, so the dispatcher records the call as refused.
    """

    refused: bool = False
    statements: int = 0


def is_plain_select(sql):
    """Return whether ``sql`` is one statement that starts with ``SELECT``.

    The rule is strict on purpose:

    - The text must start with the keyword itself. A statement that starts
      with whitespace or a comment is refused, because a comment can hide the
      real first keyword from a simple check.
    - ``WITH`` is refused: a common table expression can end in INSERT,
      UPDATE or DELETE. The ORM reads of the tools never send it.
    - A semicolon is refused, so a second statement cannot follow. The ORM
      sends values as parameters, so a read never contains one in its text.
    - ``PRAGMA``, ``ATTACH``, ``INSERT ... SELECT`` and every other statement
      do not start with SELECT and are refused.
    """
    if not isinstance(sql, str) or len(sql) < 7:
        return False
    if sql[:6].upper() != 'SELECT':
        return False
    if sql[6] not in ' \n\t(':
        return False
    return ';' not in sql


def _wrapper(state):
    def refuse_writes(execute, sql, params, many, context):
        state.statements += 1
        # executemany is a bulk write path; a read never needs it.
        if many or not is_plain_select(sql):
            state.refused = True
            raise WriteRefused()
        return execute(sql, params, many, context)

    return refuse_writes


def _sqlite_query_only(connection, stack):
    """Set ``PRAGMA query_only`` on an SQLite connection until the guard ends."""
    if connection.vendor != 'sqlite':
        return
    connection.ensure_connection()
    raw = connection.connection
    previous = raw.execute('PRAGMA query_only').fetchone()[0]
    raw.execute('PRAGMA query_only = ON')

    def restore():
        # A closed connection needs no restore: a new one starts writable.
        if connection.connection is raw:
            raw.execute('PRAGMA query_only = %s' % ('ON' if previous else 'OFF'))

    stack.callback(restore)


@contextmanager
def read_only():
    """Refuse every statement except a plain SELECT while the block runs.

    Yields a ``GuardState``. A refused statement raises ``WriteRefused``.
    """
    state = GuardState()
    with ExitStack() as stack:
        for connection in connections.all():
            _sqlite_query_only(connection, stack)
            stack.enter_context(connection.execute_wrapper(_wrapper(state)))
        yield state
