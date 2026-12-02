"""Authenticated experimental metadata API. No production registration or cloud writes."""
import hmac
import json
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, FileResponse
from pathlib import Path
import hashlib
from starlette.concurrency import run_in_threadpool
from fastapi.security import HTTPBasic
from fastapi import Depends
from .library_store import SectionStore, StoreError, MAX_RECORD

def create_app(store: SectionStore, user: str, password: str, origin: str, preview_root=None, studio=None):
    if not user or ":" in user or len(password)<24 or not origin.startswith(("https://","http://127.0.0.1:")):
        raise ValueError("Private origin and strong credentials required")
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    auth=HTTPBasic(auto_error=False)
    expected=(user+":"+password).encode()
    @app.middleware("http")
    async def protect(request,call_next):
        response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        return response
    @app.exception_handler(StoreError)
    async def error(request,exc):
        return JSONResponse({"detail":str(exc)},status_code=exc.status)
    def authorize(request: Request, credentials=Depends(auth)):
        if not credentials or not hmac.compare_digest((credentials.username+":"+credentials.password).encode(),expected):
            from fastapi import HTTPException
            raise HTTPException(401,"Autenticação necessária",headers={"WWW-Authenticate":"Basic"})
        if request.headers.get("sec-fetch-site")=="cross-site" or (request.headers.get("origin") and request.headers["origin"]!=origin):
            raise StoreError(403,"Origem não autorizada")
        if request.method in ("PUT","POST") and request.headers.get("origin")!=origin:
            raise StoreError(403,"Origem obrigatória")
    @app.get("/api/sections/{item_id}",dependencies=[Depends(authorize)])
    def read(item_id:str):
        return store.get(item_id)
    @app.put("/api/sections/{item_id}",dependencies=[Depends(authorize)])
    async def write(item_id:str,request:Request):
        if request.headers.get("content-type","").split(";")[0].strip()!="application/json":
            raise StoreError(415,"Use JSON")
        body=bytearray()
        async for chunk in request.stream():
            if len(body)+len(chunk)>MAX_RECORD:
                raise StoreError(413,"Marcações muito grandes")
            body.extend(chunk)
        try:
            payload=json.loads(body)
        except (ValueError,UnicodeError):
            raise StoreError(400,"JSON inválido")
        if not isinstance(payload,dict):
            raise StoreError(400,"JSON inválido")
        return await run_in_threadpool(store.save,item_id,payload.get("record"),payload.get("expected_revision"))

    @app.get("/api/section-library",dependencies=[Depends(authorize)])
    def catalog():
        return store.catalog()

    @app.get("/api/section-library/{item_id}/score",dependencies=[Depends(authorize)])
    def score(item_id:str):
        data,_,_=store.score(item_id)
        return Response(data,media_type="application/vnd.recordare.musicxml+xml",
                        headers={"X-Score-Fingerprint":hashlib.sha256(data).hexdigest()})

    if studio is not None:
        studio.register(app,authorize)

    # Opt-in, same-origin preview. Never serve the repository root, database or library directory.
    if preview_root is not None:
        root=Path(preview_root).resolve(strict=True)
        assets={"experiments/structure/":"experiments/structure/index.html",
                "experiments/structure/index.html":"experiments/structure/index.html",
                "experiments/structure/sections.js":"experiments/structure/sections.js",
                "experiments/structure/staff-sections.js":"experiments/structure/staff-sections.js",
                "experiments/structure/studio.js":"experiments/structure/studio.js",
                "score-format.js":"score-format.js","drum-grid.js":"drum-grid.js",
                "vendor/alphatab/alphaTab.min.js":"vendor/alphatab/alphaTab.min.js"}
        for font in ("Bravura.woff2","Bravura.woff","Bravura.otf","Bravura.eot","Bravura.svg"):
            name="vendor/alphatab/font/"+font
            assets[name]=name
        @app.get("/{asset:path}",dependencies=[Depends(authorize)])
        def preview_asset(asset:str):
            name=assets.get(asset)
            if name is None:
                raise StoreError(404,"Recurso não disponível")
            path=(root/name).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise StoreError(404,"Recurso não disponível")
            return FileResponse(path)
    return app
