"""How the API reads a request and marks its answers."""

import json
from functools import wraps

from django.http import HttpResponseBadRequest
from ninja.parser import Parser


class StrictParser(Parser):
    """Read JSON whose text can be stored.

    JSON can name half of a surrogate pair (``"\\ud800"``), which no encoding
    writes. The parser refuses it, and the answer is 400.
    """

    def parse_body(self, request):
        data = json.loads(request.body)
        json.dumps(data, ensure_ascii=False).encode()
        return data


def strict_body(view):
    """Give a view that is not of this API the same rule for the text of a request."""

    @wraps(view)
    def checked(request, *args, **kwargs):
        if request.body:
            try:
                StrictParser().parse_body(request)
            except (ValueError, RecursionError):
                return HttpResponseBadRequest()
        return view(request, *args, **kwargs)

    return checked


def private_answers(get_response):
    """Tell the browser and a proxy to keep no answer of the API: it holds private records."""

    def middleware(request):
        response = get_response(request)
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    return middleware
