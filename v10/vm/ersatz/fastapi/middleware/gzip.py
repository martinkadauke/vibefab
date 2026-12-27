class GZipMiddleware:
    """not needed here: the pages that ask are on the same machine, and vibeFab packs what it sends"""
    def __init__(self, app, **k):
        self.app = app

    async def __call__(self, scope, receive, send):
        await self.app(scope, receive, send)
