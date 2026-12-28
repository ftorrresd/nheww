"""What another app shares with nheww (Android's Share menu), when it reaches the program.

It should not: the app's service worker takes it and keeps it on the device (web/worker/sw.ts). It
comes here while a device has no service worker yet, or one from before sharing existed. The
browser itself sends it, as a form, so it has no Origin of ours; and any other site can make a
browser send the same.

So nothing is done with it. It is read, because a browser that is cut off while it sends shows an
error and not the answer, and forgotten piece by piece. The answer is the page where the app looks
for what was shared, finds nothing, and asks the person to share it again. By then the service
worker is there.
"""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

ADDRESS = "/compartilhar"  # as in web/manifest.json and web/worker/sw.ts
FROM_ANYWHERE = {("POST", ADDRESS)}
PAGE = "/#/compartilhado"  # SHARED in web/src/place.ts

# The proxy's limits (Caddyfile): with the cookie of a device, and without. A stranger's is higher
# here, and only matters where there is no proxy.
MOST_READ = 64 * 1024 * 1024
MOST_OF_A_STRANGER = 256 * 1024

# Shown by the browser as it is, in the place of the app. The proxy says the same (Caddyfile).
TOO_MUCH = "Não recebi o que você compartilhou. Feche e abra o nheww, e compartilhe de novo."


def routes() -> list[Route]:
    async def drop(request: Request) -> Response:
        known = hasattr(request.state, "device")
        most, read = MOST_READ if known else MOST_OF_A_STRANGER, 0
        async for piece in request.stream():
            read += len(piece)
            if read > most:
                return PlainTextResponse(TOO_MUCH, 413)
        return RedirectResponse(PAGE, 303)

    return [Route(ADDRESS, drop, methods=["POST"], max_body_size=2**50)]  # it counts by itself
