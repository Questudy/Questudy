import webbrowser

import uvicorn


class LocalServer(uvicorn.Server):
    async def startup(self, sockets=None):
        # Open the browser only after Uvicorn has successfully bound the port.
        await super().startup(sockets=sockets)
        if not self.started:
            return

        from backend.main import FRONTEND_DIST

        # 빌드한 화면이 있으면 화면을, 없으면 Swagger UI를 연다
        path = "/" if (FRONTEND_DIST / "index.html").is_file() else "/docs"
        url = f"http://{self.config.host}:{self.config.port}{path}"
        try:
            opened = webbrowser.open(url)
        except (webbrowser.Error, OSError):
            opened = False
        if not opened:
            print(f"Open in your browser: {url}", flush=True)


if __name__ == "__main__":
    try:
        LocalServer(
            uvicorn.Config("backend.main:app", host="127.0.0.1", port=8000)
        ).run()
    except KeyboardInterrupt:
        pass
