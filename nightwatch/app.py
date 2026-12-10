from fastapi import FastAPI,Request
from contextlib import asynccontextmanager
from starlette.responses import JSONResponse
from .compiler import Compiler
from .engine import Service
from .validation import Invalid,parse_body,validate

def create_app(compiler=None):
    compiler=compiler or Compiler()
    @asynccontextmanager
    async def lifespan(app):
        yield
        if hasattr(compiler,'close'): await compiler.close()
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,redirect_slashes=False,lifespan=lifespan)
    service=Service(compiler)
    app.state.service=service

    @app.get('/health')
    async def health(): return JSONResponse({'status':'ok'})

    @app.post('/decide')
    async def decide(request:Request):
        try:
            event=validate(parse_body(await request.body()))
            status,body=await service.deliver(event)
            return JSONResponse(body,status_code=status)
        except Invalid as exc: return JSONResponse({'error':exc.code},status_code=exc.status)
    return app

app=create_app()
