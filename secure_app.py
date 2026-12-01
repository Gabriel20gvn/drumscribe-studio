"""Private, same-origin deployment entrypoint. Requires HTTPS at the hosting proxy.
This is an experimental access gate, not a public multi-user service.
"""
import asyncio
import base64
import binascii
import hmac
import os
import re

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

USER = os.environ.get("DRUMSCRIBE_USER", "")
PASSWORD = os.environ.get("DRUMSCRIBE_PASSWORD", "")
ORIGIN = os.environ.get("DRUMSCRIBE_ORIGIN", "").rstrip("/")
MAX_BODY = 32 * 1024 * 1024
if not USER or ":" in USER or len(PASSWORD) < 24 or not ORIGIN:
    raise RuntimeError("Set DRUMSCRIBE_USER, a strong DRUMSCRIBE_PASSWORD (24+ chars), and DRUMSCRIBE_ORIGIN")
if not (ORIGIN.startswith("https://") or re.fullmatch(r"http://127\.0\.0\.1:\d+", ORIGIN)):
    raise RuntimeError("HTTPS required outside local tests")
if os.environ.get("GITHUB_TOKEN"):
    raise RuntimeError("Do not inject a GitHub write token in the private upload-only server")

os.environ["DRUMSCRIBE_PRIVATE_MODE"] = "1"
from app import app as backend


class PrivateGate:
    def __init__(self, target):
        self.target = target
        self.busy = asyncio.Lock()
        self.expected = (USER + ":" + PASSWORD).encode("utf-8")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.target(scope, receive, send)
            return
        headers = Headers(scope=scope)
        async def reject(status, detail, extra=None):
            response = JSONResponse({"detail": detail}, status_code=status,
                                    headers={"Cache-Control":"no-store", **(extra or {})})
            await response(scope, receive, send)

        scheme, _, encoded = headers.get("authorization", "").partition(" ")
        try:
            supplied = base64.b64decode(encoded, validate=True) if scheme.lower()=="basic" else b""
        except (ValueError, binascii.Error):
            supplied = b""
        if not hmac.compare_digest(supplied, self.expected):
            return await reject(401, "Autenticação necessária.",
                                {"WWW-Authenticate": 'Basic realm="DrumScribe", charset="UTF-8"'})
        origin = headers.get("origin")
        if (origin and origin != ORIGIN) or headers.get("sec-fetch-site") == "cross-site":
            return await reject(403, "Origem não autorizada.")
        method = scope["method"]
        path = scope["path"]
        # No remote deletion, arbitrary URLs, or cloud token operations in this candidate.
        if method not in {"GET", "HEAD", "POST"} or (method == "POST" and path != "/api/process"):
            return await reject(405, "Operação desativada neste ambiente.")
        if path.startswith("/api/files/") or re.match(r"^/api/library/[^/]+/", path):
            filename = path.rsplit("/", 1)[-1]
            valid = {"partitura_bateria.musicxml", "partitura_bateria.mid", "drums.mp3",
                     "vocals.mp3", "bass.mp3", "other.mp3", "no_drums.mp3"}
            if filename not in valid and not (filename.endswith("_kit_bateria.zip") and ".." not in filename):
                return await reject(404, "Arquivo indisponível.")
            if ".." in path.split("/"):
                return await reject(404, "Arquivo indisponível.")

        async def private_send(message):
            if message["type"] == "http.response.start":
                filtered = [(k,v) for k,v in message.get("headers", [])
                            if k.lower() not in {b"cache-control",b"access-control-allow-origin",
                                                 b"access-control-allow-credentials"}]
                filtered += [(b"cache-control",b"no-store"),(b"x-content-type-options",b"nosniff")]
                message = dict(message, headers=filtered)
            await send(message)

        if method != "POST":
            return await self.target(scope, receive, private_send)
        length = headers.get("content-length", "")
        if not length.isascii() or not length.isdigit() or len(length)>10:
            return await reject(411, "Content-Length obrigatório.")
        if int(length) > MAX_BODY:
            return await reject(413, "Envio acima de 32 MiB.")
        if self.busy.locked():
            return await reject(429, "Já existe um processamento em andamento.")
        # Hold through FastAPI BackgroundTasks, which runs before the ASGI call returns.
        async with self.busy:
            chunks = []
            size = 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > MAX_BODY or size > int(length):
                    return await reject(413, "Envio excede o limite declarado.")
                chunks.append(message)
                if not message.get("more_body", False):
                    break
            if size != int(length):
                return await reject(400, "Tamanho de envio inválido.")
            async def replay():
                if chunks:
                    return chunks.pop(0)
                return await receive()
            await self.target(scope, replay, private_send)


app = PrivateGate(backend)
