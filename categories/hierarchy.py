# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Read the category tree of one owner.

The *family* of a category is the category, its descendants (children,
grandchildren and lower levels) and its ancestors. Two budgets in one family
count the same expenses, so planning rejects them in the same month and
currency. ``planning.models`` and ``planning.services`` use these reads, and
``categories`` (layer 2) owns them, so the plan records do not import a
planning service (docs/v2/architecture.md#target-layers).
"""
from collections import defaultdict

from categories.models import Category


def category_parents(user):
    """Return ``{category pk: parent pk or None}`` for the categories of ``user``."""
    return dict(Category.objects.filter(user=user).values_list('pk', 'parent_category_id'))


def descendants(parents, category_id):
    """Return ``category_id`` and every category below it in ``parents``."""
    result = {category_id}
    pending = [category_id]
    children = defaultdict(list)
    for child, parent in parents.items():
        children[parent].append(child)
    while pending:
        for child in children[pending.pop()]:
            if child not in result:
                result.add(child)
                pending.append(child)
    return result


def category_family(user, category_id):
    """Categories which would overlap the selected category's budget."""
    parents = category_parents(user)
    result = descendants(parents, category_id)
    parent = parents.get(category_id)
    while parent and parent not in result:
        result.add(parent)
        parent = parents.get(parent)
    return result
