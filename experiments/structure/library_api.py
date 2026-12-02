"""Authenticated experimental metadata API. No production registration or cloud writes."""
import hmac
import json
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic
from fastapi import Depends
from .library_store import SectionStore, StoreError, MAX_RECORD

def create_app(store: SectionStore, user: str, password: str, origin: str):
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
        if request.method=="PUT" and request.headers.get("origin")!=origin:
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
        return store.save(item_id,payload.get("record"),payload.get("expected_revision"))
    return app
