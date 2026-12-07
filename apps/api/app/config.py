import os, hmac, hashlib, logging
from pathlib import Path
from .catalog import LOCAL_MODELS, LOCAL_PRESETS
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
PRESETS=LOCAL_PRESETS
if PUBLIC_LANG not in PRESETS: raise RuntimeError('Invalid PUBLIC_LANGUAGE')
PUBLIC_MAX=250; ADMIN_MAX=4000; MAX_BODY=9*1024*1024
GLOBAL_DAY=int(os.getenv('PUBLIC_DAILY_LIMIT','40')); CLIENT_DAY=int(os.getenv('PUBLIC_CLIENT_LIMIT','5'))
OMNI=os.getenv('OMNIROUTE_BASE_URL','').rstrip('/'); OMNI_KEY=os.getenv('OMNIROUTE_API_KEY','')
LOG=logging.getLogger('voice-service')

MODELS=LOCAL_MODELS
BROWSER_DEFAULT=os.getenv('PUBLIC_BROWSER_ENABLED','false').lower()=='true'
