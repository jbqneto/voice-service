from fastapi import APIRouter, Request, HTTPException
from ..config import PUBLIC_MAX, PUBLIC_LANG, PRESETS, CLIENT_DAY, GLOBAL_DAY, BROWSER_DEFAULT, MODELS
from ..schemas import PublicSpeech, Speech, Telemetry
from ..repositories.storage import enabled, setting
from ..security.auth import charge, client
from ..providers import pocket
from ..services.speech import generate
from ..services.metrics import record
from datetime import datetime, timezone
router=APIRouter()
@router.get('/api/public/config')
def public_config(): return {'enabled':enabled() and not setting('maintenance'), 'browser_enabled':setting('browser',BROWSER_DEFAULT) and not setting('maintenance'),'telemetry_enabled':setting('telemetry') and not setting('maintenance'),'max_chars':PUBLIC_MAX,'language':PUBLIC_LANG,'voices':PRESETS[PUBLIC_LANG],'per_day':CLIENT_DAY}
@router.post('/api/public/speech')
def public_speech(body:PublicSpeech,request:Request):
    if not enabled() or setting('maintenance'): raise HTTPException(403,'Demonstração pública desativada')
    if body.voice not in PRESETS[PUBLIC_LANG] or not body.text.strip(): raise HTTPException(422,'Entrada inválida')
    if pocket.ENGINE_LOCK.locked(): raise HTTPException(429,'Motor ocupado')
    day=datetime.now(timezone.utc).strftime('%Y%m%d'); charge([(f'p:{day}:all',GLOBAL_DAY),(f'p:{day}:{client(request)}',CLIENT_DAY)])
    return generate(Speech(model=next(m for m,l in MODELS.items() if l==PUBLIC_LANG), input=body.text,voice=body.voice),scope='public')

@router.post('/api/public/events',status_code=204)
def telemetry(body:Telemetry,request:Request):
    if not setting('telemetry') or setting('maintenance'): raise HTTPException(403,'Telemetria desativada')
    day=datetime.now(timezone.utc).strftime('%Y%m%d')
    charge([(f'p:{day}:telemetry:all',5000),(f'p:{day}:telemetry:{client(request)}',100)])
    record('browser','browser',body.event,body.duration_ms)
