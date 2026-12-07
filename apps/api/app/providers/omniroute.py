import threading
import httpx
from fastapi import HTTPException
from ..config import OMNI, OMNI_KEY
from ..catalog import REMOTE_MODELS
from .pocket import exclusive
from .base import TtsProvider
REMOTE_LOCK=threading.Lock()
class OmniRouteProvider(TtsProvider):
    name="omniroute"
    def models(self):
        return [m.model_dump() for m in REMOTE_MODELS.values()] if OMNI and OMNI_KEY else []
    def capabilities(self):
        return {"synthesis":bool(self.models()),"voice_cloning":False,"formats":sorted({f for m in self.models() for f in m['formats']}),"languages":[],"speed_control":None,"streaming":False}
    def generate(self,body,private=True):
        if not private: raise HTTPException(403,"Private provider")
        model = REMOTE_MODELS.get(body.model)
        if not OMNI or not OMNI_KEY or model is None or body.voice not in model.voices: raise HTTPException(422,'Rota OmniRoute não configurada ou não permitida')
        if body.response_format not in model.formats: raise HTTPException(422,'Formato não suportado por este modelo')
        if not model.speed_control and body.speed != 1: raise HTTPException(422,'Este modelo aceita apenas velocidade 1.0')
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
                return bytes(data)
            except (httpx.HTTPError,ValueError): raise HTTPException(502,'Falha na rota OmniRoute. Confira configuração e modelo.') from None
