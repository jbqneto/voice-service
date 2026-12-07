import time
from fastapi import HTTPException
from fastapi.responses import Response
from ..providers.registry import registry
from .metrics import record


def generate(body, provider='local', scope='admin'):
    started=time.monotonic()
    try:
        data=registry.resolve(provider).generate(body, private=scope!='public')
    except HTTPException:
        record(scope,provider,'generation_failed',int((time.monotonic()-started)*1000)); raise
    record(scope,provider,'generation_completed',int((time.monotonic()-started)*1000))
    return Response(data,media_type={'wav':'audio/wav','mp3':'audio/mpeg'}[body.response_format])
