# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Template filter for a signed amount in the active number format."""
from django import template
from django.template.defaultfilters import floatformat

register = template.Library()


@register.filter
def signed_amount(value):
    """Return ``value`` with two decimals and a "+" before a positive value.

    A negative value keeps its "-" and zero has no sign. This is the same rule
    as ``banking/_signed_amount.html``, for text inside a translated sentence.
    """
    text = floatformat(value, 2)
    return f'+{text}' if value > 0 else text
