"""The whole site under one address: the web pages, and the API under /api.

    uvicorn --factory app.site:make_site --app-dir backend

Run "npm --prefix frontend run build" first. While developing, Vite serves the
pages instead, and passes /api on in the same way.
"""

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from app import demo
from app.api import app as api
from app.database import PROJECT_FOLDER
from app.front_door import FrontDoor

PAGES = PROJECT_FOLDER / "frontend" / "dist"


class Pages(StaticFiles):
    """The built pages. Addresses such as /cases/5 are handled inside the page."""

    async def get_response(self, path, scope):
        is_asset = path.replace("\\", "/").startswith("assets/")
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or is_asset:
                raise
            response = await super().get_response("index.html", scope)
        # The name of an asset changes with its contents, so it can be kept for
        # good. The page itself must be checked, or visitors would keep an old one.
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if is_asset else "no-cache"
        )
        # Run only our own scripts, and never inside another site's frame.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


def make_site(pages=PAGES) -> Starlette:
    demo.is_on()  # a wrong setting should stop the start, not the first visitor
    return Starlette(
        routes=[Mount("/api", app=api), Mount("/", app=Pages(directory=pages, html=True))],
        middleware=[Middleware(FrontDoor)],
    )
