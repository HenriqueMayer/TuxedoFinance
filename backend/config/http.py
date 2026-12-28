"""How the API reads a request and marks its answers."""

import json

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


def private_answers(get_response):
    """Tell the browser and a proxy to keep no answer of the API: it holds private records."""

    def middleware(request):
        response = get_response(request)
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    return middleware
