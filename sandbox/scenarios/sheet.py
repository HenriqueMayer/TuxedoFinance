# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved sheets of the Plan area: only the changes of the person.

A sheet stores no snapshot. ``planning.views.sheet`` captures the live records
and applies these changes each time the sheet opens, so a saved sheet always
follows the current records.
"""
from sandbox.scenarios.base import BaseKind, unsupported


class SheetKind(BaseKind):
    kind = 'sheet'

    def upgrade(self, payload):
        payload = super().upgrade(payload)
        changes = payload.get('changes')
        payload['changes'] = {'cells': {}, 'manual': [], 'clt': {}, **(changes if isinstance(changes, dict) else {})}
        return payload

    def check(self, user_id, payload):
        super().check(user_id, payload)
        changes = payload['changes']
        if (not isinstance(changes['cells'], dict) or not isinstance(changes['clt'], dict)
                or not isinstance(changes['manual'], list)
                or any(not isinstance(item, dict) or not isinstance(item.get('id'), str)
                       for item in changes['manual'])):
            raise unsupported()

    def calculate(self, user, payload):
        # A saved sheet has no frozen result; the view calculates it on live records.
        return ()

    def legacy_result(self, user, payload):
        raise unsupported()
