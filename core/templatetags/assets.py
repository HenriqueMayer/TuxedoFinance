# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from django import template

from core.assets import asset_url, frontend_revision, request_assets

register = template.Library()


@register.simple_tag(takes_context=True)
def asset(context, name):
    request = context.get('request')
    return request_assets(request).url(name) if request is not None else asset_url(name)


@register.simple_tag(takes_context=True)
def asset_revision(context):
    request = context.get('request')
    if request is not None and hasattr(request, 'tuxedo_asset_revision'):
        return request.tuxedo_asset_revision
    if request is not None:
        request.tuxedo_asset_revision = request_assets(request).revision
        return request.tuxedo_asset_revision
    return frontend_revision()
