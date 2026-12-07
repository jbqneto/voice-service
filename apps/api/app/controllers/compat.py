from fastapi import APIRouter, Depends
from ..config import MODELS
from ..schemas import Speech
from ..security.auth import api_key
from ..providers import pocket
from ..services.speech import generate
router=APIRouter()

@router.get('/v1/models',dependencies=[Depends(api_key)])
def models(): return {'object':'list','data':[{'id':m,'object':'model','owned_by':'local','created':0} for m in MODELS]}
@router.get('/v1/audio/voices',dependencies=[Depends(api_key)])
def api_voices(): return {'data':pocket.catalog()}
@router.post('/v1/audio/speech',dependencies=[Depends(api_key)])
def api_speech(body:Speech): return generate(body,scope='api')
@router.post('/api/private/omniroute/speech',dependencies=[Depends(api_key)])
def private_omni_speech(body:Speech): return generate(body,'omniroute','api')
