from fastapi.responses import JSONResponse
from ..config import MAX_BODY
class BoundedBody:
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http': return await self.app(scope,receive,send)
        async def secured(message):
            if message['type']=='http.response.start':
                message['headers'] += [(b'x-content-type-options',b'nosniff'),(b'x-frame-options',b'DENY'),(b'referrer-policy',b'no-referrer'),(b'cache-control',b'no-store'),(b'content-security-policy',b"default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")]
            await send(message)
        if scope['method'] in ('POST','PUT','PATCH'):
            chunks=[]; total=0
            while True:
                msg=await receive()
                if msg['type']=='http.disconnect': return
                b=msg.get('body',b''); total+=len(b)
                if total>MAX_BODY: return await JSONResponse({'detail':'Upload muito grande'},413)(scope,receive,secured)
                chunks.append(b)
                if not msg.get('more_body'): break
            done=False
            async def replay():
                nonlocal done
                if not done: done=True; return {'type':'http.request','body':b''.join(chunks),'more_body':False}
                return await receive()
            return await self.app(scope,replay,secured)
        return await self.app(scope,receive,secured)
