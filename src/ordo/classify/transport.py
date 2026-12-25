"""Opening one HTTP request, on terms that suit an excerpt.

`urllib` has two defaults that are right for fetching a web page and wrong for
sending somebody's document to a model.

**It honours the proxy variables for every host, this machine included.**
`http_proxy` is commonly set for a whole session, and unless `no_proxy` happens
to name the loopback address exactly as the configuration spells it, a request
to a model on this machine is handed to the proxy instead.  Here a host that is
this machine is always reached directly.  Any other host keeps the proxy, which
on some networks is the only way out.

**It follows redirects, carrying the headers along.**  One of those headers is
the API key.  A redirected POST also arrives as a GET without its body, so
following one never produced an answer; it is reported instead.

Which hosts are this machine is `is_loopback`'s decision, the same one the
configuration uses to tell `local` from `remote`.  A second list would sooner
or later disagree with the first.
"""

from __future__ import annotations

import urllib.request
from email.message import Message
from typing import IO, Any

from ordo.config.models import is_loopback

__all__ = ["RedirectedError", "open_request"]


class RedirectedError(Exception):
    """The server answered with a redirect, which is never followed.

    Not an `OSError`, so that a caller treating those as "could not be reached"
    does not describe a server that did answer that way.  The message leaves
    out where the redirect points: that address is chosen by the server and can
    carry a token.
    """

    def __init__(self, code: int) -> None:
        super().__init__(
            f"the server answered {code}, a redirect, and ordo does not follow those; "
            "set `host` to the final address"
        )


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Stop at the first redirect, before its target is even parsed."""

    def http_error_302(
        self,
        req: urllib.request.Request,  # noqa: ARG002 — the signature is urllib's
        fp: IO[bytes],
        code: int,
        msg: str,  # noqa: ARG002
        headers: Message,  # noqa: ARG002
    ) -> None:
        fp.close()
        raise RedirectedError(code)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def open_request(request: urllib.request.Request, *, host: str, timeout: float) -> Any:
    """Send `request` to `host`, and return the response to read.

    The opener is built for each call.  `urllib.request.urlopen` keeps the
    first one it builds for the life of the process, together with the proxies
    that were set at that moment.
    """
    handlers: list[urllib.request.BaseHandler] = [_RefuseRedirects()]
    if is_loopback(host):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)
