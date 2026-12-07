import os, io, time, hmac, hashlib, secrets, sqlite3, threading, tempfile, subprocess, uuid, logging, gc, wave, ipaddress
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Literal
from fastapi import FastAPI, Request, HTTPException, UploadFile, File, Form, Depends
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import httpx

ROOT=Path(__file__).parent
DATA=Path(os.getenv('DATA_DIR','./data')).resolve(); DATA.mkdir(parents=True,exist_ok=True)
VOICES=DATA/'voices'; VOICES.mkdir(exist_ok=True,mode=0o700)
USERNAME=os.getenv('ADMIN_USERNAME','').strip(); KEY=os.getenv('ADMIN_API_KEY',''); PASSWORD=os.getenv('ADMIN_PASSWORD','')
if not USERNAME or len(USERNAME)>128 or len(KEY)<32 or len(PASSWORD)<12 or KEY==PASSWORD:
    raise RuntimeError('Set ADMIN_USERNAME, ADMIN_PASSWORD (12+ chars) and a distinct ADMIN_API_KEY (32+ chars)')
# Derive a dedicated signing key; rotating any admin credential invalidates sessions.
SESSION=hmac.new(KEY.encode(),b'voice-studio/session/v2\0'+USERNAME.encode()+b'\0'+PASSWORD.encode(),hashlib.sha256).hexdigest()
SECURE=os.getenv('SECURE_COOKIE','true').lower()=='true'
PUBLIC_DEFAULT=os.getenv('PUBLIC_ENABLED','false').lower()=='true'
PUBLIC_LANG=os.getenv('PUBLIC_LANGUAGE','english')
PRESETS={'english':['marius','javert','george','anna','alba'],'portuguese':['rafael']}
if PUBLIC_LANG not in PRESETS: raise RuntimeError('Invalid PUBLIC_LANGUAGE')
PUBLIC_MAX=250; ADMIN_MAX=4000; MAX_BODY=9*1024*1024
GLOBAL_DAY=int(os.getenv('PUBLIC_DAILY_LIMIT','40')); CLIENT_DAY=int(os.getenv('PUBLIC_CLIENT_LIMIT','5'))
OMNI=os.getenv('OMNIROUTE_BASE_URL','').rstrip('/'); OMNI_KEY=os.getenv('OMNIROUTE_API_KEY',''); OMNI_MODELS=[x.strip() for x in os.getenv('OMNIROUTE_MODELS','').split(',') if x.strip()]; OMNI_VOICES=[x.strip() for x in os.getenv('OMNIROUTE_VOICES','alloy').split(',') if x.strip()]
LOG=logging.getLogger('voice-studio')
app=FastAPI(title='Voice Studio',docs_url=None,redoc_url=None,openapi_url=None)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
ENGINE_LOCK=threading.Lock(); REMOTE_LOCK=threading.Lock(); model=None; loaded_language=None

def db():
    c=sqlite3.connect(DATA/'studio.sqlite3',timeout=5); c.row_factory=sqlite3.Row; return c
with db() as c:
    c.executescript('''CREATE TABLE IF NOT EXISTS voices(id TEXT PRIMARY KEY,name TEXT,language TEXT,created INTEGER); CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT); CREATE TABLE IF NOT EXISTS quota(bucket TEXT PRIMARY KEY,n INTEGER); CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,expires INTEGER);''')

def enabled():
    with db() as c: r=c.execute("SELECT value FROM settings WHERE key='public'").fetchone()
    return r['value']=='1' if r else PUBLIC_DEFAULT

def signature(s): return hmac.new(SESSION.encode(),s.encode(),hashlib.sha256).hexdigest()
def same(a,b): return hmac.compare_digest(a.encode(),b.encode())
TRUSTED_PROXIES=[ipaddress.ip_network(x.strip(),strict=False) for x in os.getenv('TRUSTED_PROXY_IPS','').split(',') if x.strip()]
def trusted(ip):
    try: return any(ipaddress.ip_address(ip) in n for n in TRUSTED_PROXIES)
    except ValueError: return False
def client(request):
    peer=request.client.host if request.client else 'unknown'
    if trusted(peer):
        for candidate in reversed(request.headers.get('X-Forwarded-For','').split(',')):
            candidate=candidate.strip()
            try: ipaddress.ip_address(candidate)
            except ValueError: continue
            if not trusted(candidate): peer=candidate; break
    return signature(peer)[:24]
def charge(buckets):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        for k,limit in buckets:
            r=c.execute('SELECT n FROM quota WHERE bucket=?',(k,)).fetchone()
            if limit<=0 or (r and r['n']>=limit): raise HTTPException(429,'Limite atingido. Tente mais tarde.')
        for k,_ in buckets: c.execute('INSERT INTO quota VALUES (?,1) ON CONFLICT(bucket) DO UPDATE SET n=n+1',(k,))
        # bounded retention of daily buckets; login buckets cleaned independently
        day=datetime.now(timezone.utc).strftime('%Y%m%d')
        c.execute("DELETE FROM quota WHERE bucket LIKE 'p:%' AND substr(bucket,3,8) < ?",(day,))
        c.execute("DELETE FROM quota WHERE bucket LIKE 'l:%' AND CAST(substr(bucket,3,12) AS INTEGER) < ?",(int(time.time()//300)-2,))

def session_hash(token): return signature('session:'+token)
def session_ok(request):
    token=request.cookies.get('studio_session','')
    if len(token)!=64: return False
    with db() as c:
        return c.execute('SELECT 1 FROM sessions WHERE token_hash=? AND expires>?',(session_hash(token),int(time.time()))).fetchone() is not None

def session_admin(request:Request):
    if not session_ok(request): raise HTTPException(401,'Login necessário')
    if request.method not in ('GET','HEAD') and request.headers.get('X-Studio-Request')!='1': raise HTTPException(403,'CSRF protection')

def api_key(request:Request):
    if not same(request.headers.get('Authorization',''),'Bearer '+KEY): raise HTTPException(401,'Invalid API key',headers={'WWW-Authenticate':'Bearer'})

def admin(request:Request):
    # The same private endpoints accept either the single API key or an admin session.
    if 'Authorization' in request.headers: return api_key(request)
    return session_admin(request)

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
app.add_middleware(BoundedBody)

@contextmanager
def exclusive(lock):
    if not lock.acquire(blocking=False): raise HTTPException(429,'Motor ocupado. Tente novamente.',headers={'Retry-After':'10'})
    try: yield
    finally: lock.release()

def get_model(language):
    global model,loaded_language
    if language not in PRESETS: raise HTTPException(422,'Idioma inválido')
    if model is None or loaded_language!=language:
        model=None; loaded_language=None; gc.collect()
        import torch
        from pocket_tts import TTSModel
        torch.set_num_threads(2)
        model=TTSModel.load_model(language=language); loaded_language=language
    return model

def lookup_voice(language,voice,private):
    if voice in PRESETS.get(language,[]): return voice
    if private:
        with db() as c: r=c.execute('SELECT id FROM voices WHERE id=? AND language=?',(voice,language)).fetchone()
        if r: return VOICES/(r['id']+'.safetensors')
    raise HTTPException(422,'Voz não disponível para este idioma')

def synthesize(language,voice,text,private,fmt='wav',speed=1.0):
    if not text.strip(): raise HTTPException(422,'Texto vazio')
    with exclusive(ENGINE_LOCK):
        ref=lookup_voice(language,voice,private)
        try:
            import numpy as np
            import scipy.io.wavfile as wav
            m=get_model(language); state=m.get_state_for_audio_prompt(ref)
            audio=m.generate_audio(state,text.strip()).detach().cpu().numpy()
            out=io.BytesIO(); wav.write(out,m.sample_rate,(np.clip(audio,-1,1)*32767).astype(np.int16)); data=out.getvalue()
            if fmt!='wav' or speed!=1:
                with tempfile.TemporaryDirectory() as d:
                    p=Path(d)/('audio.'+fmt)
                    subprocess.run(['ffmpeg','-nostdin','-v','error','-i','pipe:0','-filter:a',f'atempo={speed}','-y',str(p)],input=data,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True,timeout=60)
                    data=p.read_bytes()
            return data
        except HTTPException: raise
        except Exception as e:
            LOG.error('Local synthesis failed: %s',type(e).__name__); raise HTTPException(503,'Falha no motor local. Verifique modelos e logs.') from None

def audio_response(data,fmt='wav'):
    return Response(data,media_type={'wav':'audio/wav','mp3':'audio/mpeg'}[fmt])

class Login(BaseModel):
    username:str=Field(min_length=1,max_length=128)
    password:str=Field(min_length=1,max_length=512)
class Speech(BaseModel):
    model: str=Field(default='pocket-tts-en',max_length=100)
    input: str=Field(min_length=1,max_length=ADMIN_MAX)
    voice: str=Field(max_length=100)
    response_format: Literal['wav','mp3']='wav'
    speed: float=Field(default=1,ge=0.5,le=2)
class PublicSpeech(BaseModel):
    text:str=Field(min_length=1,max_length=PUBLIC_MAX)
    voice:str=Field(max_length=100)
class StudioSpeech(Speech): provider:Literal['local','omniroute']='local'
class Settings(BaseModel): public_enabled:bool

@app.get('/')
def home(): return FileResponse(ROOT/'static'/'index.html')
@app.get('/admin')
def dashboard(): return FileResponse(ROOT/'static'/'admin.html')
@app.get('/health')
def health(): return {'status':'ok','model_loaded':loaded_language is not None}
@app.get('/api/public/config')
def public_config(): return {'enabled':enabled(),'max_chars':PUBLIC_MAX,'language':PUBLIC_LANG,'voices':PRESETS[PUBLIC_LANG],'per_day':CLIENT_DAY}
@app.post('/api/public/speech')
def public_speech(body:PublicSpeech,request:Request):
    if not enabled(): raise HTTPException(403,'Demonstração pública desativada')
    if body.voice not in PRESETS[PUBLIC_LANG] or not body.text.strip(): raise HTTPException(422,'Entrada inválida')
    if ENGINE_LOCK.locked(): raise HTTPException(429,'Motor ocupado')
    day=datetime.now(timezone.utc).strftime('%Y%m%d'); charge([(f'p:{day}:all',GLOBAL_DAY),(f'p:{day}:{client(request)}',CLIENT_DAY)])
    return audio_response(synthesize(PUBLIC_LANG,body.voice,body.text,False))
@app.post('/api/login')
def login(body:Login,request:Request):
    if request.headers.get('X-Studio-Request')!='1': raise HTTPException(403,'CSRF protection')
    valid_user=same(body.username,USERNAME); valid_password=same(body.password,PASSWORD)
    if not (valid_user and valid_password):
        n=int(time.time()//300); charge([(f'l:{n}:all',30),(f'l:{n}:{client(request)}',5)])
        raise HTTPException(401,'Usuário ou senha inválidos')
    token=secrets.token_hex(32); expiry=int(time.time()+8*3600)
    with db() as c:
        c.execute('DELETE FROM sessions WHERE expires<=?',(int(time.time()),))
        old=request.cookies.get('studio_session','')
        if len(old)==64: c.execute('DELETE FROM sessions WHERE token_hash=?',(session_hash(old),))
        c.execute('INSERT INTO sessions VALUES (?,?)',(session_hash(token),expiry))
    r=JSONResponse({'ok':True}); r.set_cookie('studio_session',token,httponly=True,secure=SECURE,samesite='strict',max_age=8*3600,path='/'); return r
@app.post('/api/logout',dependencies=[Depends(session_admin)])
def logout(request:Request):
    with db() as c: c.execute('DELETE FROM sessions WHERE token_hash=?',(session_hash(request.cookies['studio_session']),))
    r=JSONResponse({'ok':True}); r.delete_cookie('studio_session',secure=SECURE,httponly=True,samesite='strict'); return r

def catalog():
    with db() as c: private=[dict(r) for r in c.execute('SELECT * FROM voices ORDER BY created DESC')]
    return [{'id':v,'name':v,'language':l,'private':False} for l,vs in PRESETS.items() for v in vs]+[dict(v,private=True) for v in private]
@app.get('/api/admin/config',dependencies=[Depends(admin)])
def config(): return {'voices':catalog(),'public_enabled':enabled(),'omniroute':bool(OMNI and OMNI_KEY and OMNI_MODELS),'omniroute_models':OMNI_MODELS,'omniroute_voices':OMNI_VOICES,'max_chars':ADMIN_MAX,'public_daily_limit':GLOBAL_DAY,'public_client_limit':CLIENT_DAY}
@app.put('/api/admin/settings',dependencies=[Depends(admin)])
def settings(body:Settings):
    with db() as c: c.execute("INSERT INTO settings VALUES ('public',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",('1' if body.public_enabled else '0',))
    return {'ok':True}
@app.post('/api/admin/voices',dependencies=[Depends(admin)])
def clone(name:str=Form(...,min_length=1,max_length=80),language:str=Form(...),consent:bool=Form(...),audio:UploadFile=File(...)):
    if not consent or language not in PRESETS or not name.strip(): raise HTTPException(422,'Consentimento, nome e idioma obrigatórios')
    with exclusive(ENGINE_LOCK):
        vid=str(uuid.uuid4()); dest=VOICES/(vid+'.safetensors')
        try:
            with db() as c:
                if c.execute('SELECT count(*) FROM voices').fetchone()[0]>=30: raise HTTPException(409,'Limite de 30 vozes')
            with tempfile.TemporaryDirectory() as tmp:
                src=Path(tmp)/'reference'; src.write_bytes(audio.file.read(8*1024*1024+1))
                if src.stat().st_size>8*1024*1024: raise HTTPException(413,'Arquivo acima de 8 MB')
                normalized=Path(tmp)/'reference.wav'
                subprocess.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe','-format_whitelist','wav,mp3,mov,matroska,webm,ogg,flac,aac','-i',str(src),'-vn','-t','31','-ac','1','-ar','24000','-c:a','pcm_s16le',str(normalized)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=20)
                with wave.open(str(normalized),'rb') as w: duration=w.getnframes()/w.getframerate()
                if not 3<=duration<=30: raise HTTPException(422,'A gravação deve ter de 3 a 30 segundos')
                from pocket_tts import export_model_state
                m=get_model(language); state=m.get_state_for_audio_prompt(normalized,truncate=True); export_model_state(state,dest); dest.chmod(0o600)
            with db() as c: c.execute('INSERT INTO voices VALUES (?,?,?,?)',(vid,name.strip(),language,int(time.time())))
            return {'id':vid,'name':name.strip(),'language':language}
        except HTTPException: dest.unlink(missing_ok=True); raise
        except Exception as e:
            dest.unlink(missing_ok=True); LOG.error('Voice cloning failed: %s',type(e).__name__); raise HTTPException(422,'Não foi possível clonar. Confira o áudio, HF_TOKEN e acesso aos pesos de clonagem.') from None
@app.delete('/api/admin/voices/{voice_id}',dependencies=[Depends(admin)])
def delete_voice(voice_id:str):
    with exclusive(ENGINE_LOCK):
        with db() as c:
            r=c.execute('SELECT id FROM voices WHERE id=?',(voice_id,)).fetchone()
            if not r: raise HTTPException(404,'Voz não encontrada')
            (VOICES/(r['id']+'.safetensors')).unlink(missing_ok=True); c.execute('DELETE FROM voices WHERE id=?',(voice_id,))
    return {'ok':True}

MODELS={'pocket-tts-en':'english','pocket-tts-pt':'portuguese'}
def local_speech(body):
    if body.model not in MODELS: raise HTTPException(422,'Modelo inválido')
    return audio_response(synthesize(MODELS[body.model],body.voice,body.input,True,body.response_format,body.speed),body.response_format)
@app.post('/api/admin/speech',dependencies=[Depends(admin)])
def studio_speech(body:StudioSpeech):
    if body.provider=='local': return local_speech(body)
    if not OMNI or not OMNI_KEY or body.model not in OMNI_MODELS or body.voice not in OMNI_VOICES: raise HTTPException(422,'Rota OmniRoute não configurada ou não permitida')
    with exclusive(REMOTE_LOCK):
        try:
            with httpx.Client(timeout=httpx.Timeout(120,connect=10),follow_redirects=False) as c:
                with c.stream('POST',OMNI+'/audio/speech',headers={'Authorization':'Bearer '+OMNI_KEY},json=body.model_dump(exclude={'provider'})) as r:
                    r.raise_for_status(); data=bytearray()
                    if not r.headers.get('content-type','').startswith(('audio/','application/octet-stream')): raise ValueError('not audio')
                    for chunk in r.iter_bytes():
                        data.extend(chunk)
                        if len(data)>32*1024*1024: raise ValueError('response too large')
            if body.response_format=='wav' and not (data[:4]==b'RIFF' and data[8:12]==b'WAVE'): raise ValueError('unexpected audio format')
            if body.response_format=='mp3' and not (data[:3]==b'ID3' or (len(data)>1 and data[0]==255 and data[1]&224==224)): raise ValueError('unexpected audio format')
            return audio_response(bytes(data),body.response_format)
        except (httpx.HTTPError,ValueError): raise HTTPException(502,'Falha na rota OmniRoute. Confira configuração e modelo.') from None
@app.get('/v1/models',dependencies=[Depends(api_key)])
def models(): return {'object':'list','data':[{'id':m,'object':'model','owned_by':'local','created':0} for m in MODELS]}
@app.get('/v1/audio/voices',dependencies=[Depends(api_key)])
def api_voices(): return {'data':catalog()}
@app.post('/v1/audio/speech',dependencies=[Depends(api_key)])
def api_speech(body:Speech): return local_speech(body)
@app.get('/api/admin/openapi.json',dependencies=[Depends(admin)])
def schema(): return app.openapi()

@app.post('/api/private/omniroute/speech',dependencies=[Depends(api_key)])
def private_omni_speech(body:Speech):
    return studio_speech(StudioSpeech(**body.model_dump(),provider='omniroute'))
