from fastapi import FastAPI, Depends
from .security.middleware import BoundedBody
from .security.auth import admin
from .controllers import auth, public, admin as admin_controller, compat
from .providers import pocket
app=FastAPI(title='Voice Service',version='0.3.1',docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(BoundedBody)
for controller in (auth,public,admin_controller,compat): app.include_router(controller.router)
@app.get('/health')
def health(): return {'status':'ok','model_loaded':pocket.loaded_language is not None}
@app.get('/api/admin/openapi.json',dependencies=[Depends(admin)])
def schema(): return app.openapi()
