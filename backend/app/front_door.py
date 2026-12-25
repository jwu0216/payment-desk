"""On the public server, let requests in only if they came through CloudFront.

CloudFront is the AWS service that gives the site its https address. It passes
each request on to the server, so to the server every visitor looks the same.
This finds the visitor's real address, which the request limit needs.

It is off unless the setting ORIGIN_SECRET has a value.
"""

import hmac
import ipaddress
import os

from starlette.responses import PlainTextResponse

SECRET_HEADER = b"x-origin-secret"
OWN_ADDRESS = "127.0.0.1"  # the health check, from inside the container


class FrontDoor:
    def __init__(self, app):
        self.app = app
        self.secret = os.environ.get("ORIGIN_SECRET", "").encode()

    async def __call__(self, scope, receive, send):
        if self.secret and scope["type"] == "http" and scope["client"][0] != OWN_ADDRESS:
            headers = scope["headers"]
            # Only CloudFront knows the secret. Without this check, someone could go
            # around it and claim a new address with every request.
            given = [value for name, value in headers if name == SECRET_HEADER]
            if len(given) != 1 or not hmac.compare_digest(given[0], self.secret):
                await PlainTextResponse("Not allowed.", 403)(scope, receive, send)
                return
            scope = {**scope, "client": (find_visitor(headers), 0)}
        await self.app(scope, receive, send)


def find_visitor(headers: list[tuple[bytes, bytes]]) -> str:
    """The address CloudFront saw.

    Visitors can send X-Forwarded-For themselves, with anything in it. CloudFront
    adds the real address at the end, so only the last one can be trusted.
    """
    forwarded = b",".join(value for name, value in headers if name == b"x-forwarded-for")
    last = forwarded.decode("latin-1").rsplit(",", 1)[-1].strip()
    try:
        address = ipaddress.ip_address(last)
    except ValueError:
        return "unknown"
    if address.version == 6:
        # One home gets a whole block of these, so count the block as one visitor.
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)
