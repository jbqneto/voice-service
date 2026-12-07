import threading, gc, io, tempfile, subprocess, uuid, time, wave
from pathlib import Path
from contextlib import contextmanager
from fastapi import HTTPException, UploadFile
from ..config import PRESETS, VOICES, LOG, MODELS
from ..repositories.storage import db
ENGINE_LOCK=threading.Lock(); model=None; loaded_language=None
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


def clone(name:str,language:str,consent:bool,audio:UploadFile):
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


def catalog():
    with db() as c: private=[dict(r) for r in c.execute('SELECT * FROM voices ORDER BY created DESC')]
    return [{'id':v,'name':v,'language':l,'private':False} for l,vs in PRESETS.items() for v in vs]+[dict(v,private=True) for v in private]

from .base import TtsProvider
class PocketProvider(TtsProvider):
    name='local'
    def capabilities(self):
        return {'synthesis':True,'voice_cloning':True,'formats':['wav','mp3'],'languages':list(PRESETS),'speed_control':True,'streaming':False}
    def generate(self,body,private=True):
        if body.model not in MODELS: raise HTTPException(422,'Modelo inválido')
        return synthesize(MODELS[body.model],body.voice,body.input,private,body.response_format,body.speed)
