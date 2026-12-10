from fastapi import FastAPI,Request
from starlette.responses import JSONResponse
from .compiler import Compiler
from .engine import Service
from .validation import Invalid,parse_body,validate

def create_app(compiler=None):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,redirect_slashes=False)
    service=Service(compiler or Compiler())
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
