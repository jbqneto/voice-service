from fastapi import APIRouter, HTTPException, Depends, Form, UploadFile, File
from ..config import BROWSER_DEFAULT, MODELS, ADMIN_MAX, GLOBAL_DAY, CLIENT_DAY
from ..schemas import StudioSpeech, Settings, VoiceRename
from ..repositories.storage import db, enabled, setting, set_settings
from ..security.auth import admin
from ..providers import pocket
from ..providers.registry import registry
from ..services.speech import generate
from ..services.metrics import record, summary, resources
import time
router=APIRouter()
@router.get('/api/admin/config',dependencies=[Depends(admin)])
def config(): return {'voices':pocket.catalog(),'public_enabled':enabled(),'browser_enabled':setting('browser',BROWSER_DEFAULT),'telemetry_enabled':setting('telemetry'),'maintenance':setting('maintenance'),'capabilities':registry.capabilities(),'local_models':[{'id':m,'language':l} for m,l in MODELS.items()],'omniroute':bool(registry.resolve('omniroute').models()),'omniroute_models':registry.resolve('omniroute').models(),'max_chars':ADMIN_MAX,'public_daily_limit':GLOBAL_DAY,'public_client_limit':CLIENT_DAY}
@router.put('/api/admin/settings',dependencies=[Depends(admin)])
def settings(body:Settings):
    set_settings({'public':body.public_enabled,'browser':body.browser_enabled,'telemetry':body.telemetry_enabled,'maintenance':body.maintenance})
    return {'ok':True}

@router.post('/api/admin/voices',dependencies=[Depends(admin)])
def clone(name:str=Form(...,min_length=1,max_length=80),language:str=Form(...),consent:bool=Form(...),audio:UploadFile=File(...)):
    started=time.monotonic()
    try: result=pocket.clone(name,language,consent,audio)
    except HTTPException:
        record('admin','local','clone_failed'); raise
    record('admin','local','clone_completed',int((time.monotonic()-started)*1000)); return result

@router.delete('/api/admin/voices/{voice_id}',dependencies=[Depends(admin)])
def delete_voice(voice_id:str): return pocket.delete_voice(voice_id)

@router.post('/api/admin/speech',dependencies=[Depends(admin)])
def studio_speech(body:StudioSpeech): return generate(body,body.provider)

@router.get('/api/admin/metrics',dependencies=[Depends(admin)])
def metrics(): return {'days':7,'events':summary(),'resources':resources(),'local_busy':pocket.ENGINE_LOCK.locked()}

@router.get('/api/admin/voices',dependencies=[Depends(admin)])
def voices(): return {'data':pocket.catalog()}

@router.patch('/api/admin/voices/{voice_id}',dependencies=[Depends(admin)])
def rename_voice(voice_id:str,body:VoiceRename):
    if not body.name.strip(): raise HTTPException(422,'Nome vazio')
    with db() as c:
        result=c.execute('UPDATE voices SET name=? WHERE id=?',(body.name.strip(),voice_id))
        if result.rowcount!=1: raise HTTPException(404,'Voz não encontrada')
    return {'ok':True}
