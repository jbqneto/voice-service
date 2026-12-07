import os, tempfile, sys
from pathlib import Path
os.environ.update(ADMIN_USERNAME='test-admin',ADMIN_API_KEY='k'*32,ADMIN_PASSWORD='p'*32,SECURE_COOKIE='false',PUBLIC_ENABLED='true',PUBLIC_DAILY_LIMIT='4',PUBLIC_CLIENT_LIMIT='2',DATA_DIR=tempfile.mkdtemp())
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app as a
from fastapi.testclient import TestClient
import pytest

@pytest.fixture(autouse=True)
def reset(monkeypatch):
    with a.db() as c:
        for t in ('voices','settings','quota','sessions'): c.execute('DELETE FROM '+t)
    monkeypatch.setattr(a,'synthesize',lambda *args,**kw:b'RIFFtestWAVE')
    yield

def sign_in(c):
    assert c.post('/api/login',json={'username':'test-admin','password':'p'*32},headers={'X-Studio-Request':'1'}).status_code==200

def test_public_limits_and_allowlist():
    with TestClient(a.app) as c:
        assert c.get('/api/public/config').json()['enabled']
        assert c.post('/api/public/speech',json={'text':'Hello','voice':'../secret'}).status_code==422
        assert c.post('/api/public/speech',json={'text':'x'*251,'voice':'marius'}).status_code==422
        for _ in range(2): assert c.post('/api/public/speech',json={'text':'Hello','voice':'marius'}).status_code==200
        assert c.post('/api/public/speech',json={'text':'Hello','voice':'marius'}).status_code==429

def test_admin_session_and_csrf():
    with TestClient(a.app) as c:
        assert c.get('/api/admin/config').status_code==401
        assert c.post('/api/login',json={'username':'test-admin','password':'p'*32}).status_code==403
        sign_in(c)
        assert c.get('/api/admin/config').status_code==200
        assert c.put('/api/admin/settings',json={'public_enabled':False}).status_code==403
        assert c.put('/api/admin/settings',json={'public_enabled':False},headers={'X-Studio-Request':'1'}).status_code==200
        assert c.post('/api/public/speech',json={'text':'Hello','voice':'marius'}).status_code==403
        assert c.get('/v1/models').status_code==401
        assert c.post('/api/logout',headers={'X-Studio-Request':'1'}).status_code==200
        assert c.get('/api/admin/config').status_code==401

def test_api_bearer_and_public_no_cloning():
    with TestClient(a.app) as c:
        h={'Authorization':'Bearer '+'k'*32}
        assert c.get('/v1/models',headers=h).status_code==200
        assert c.post('/v1/audio/speech',headers=h,json={'model':'pocket-tts-en','input':'hello','voice':'marius'}).status_code==200
        assert c.post('/api/admin/voices',headers=h,data={'name':'test','language':'english','consent':'false'},files={'audio':('a.wav',b'bad')}).status_code==422
        assert c.get('/api/admin/config',headers=h).status_code==200
        assert c.get('/api/admin/config',headers={'Authorization':'Bearer wrong'}).status_code==401

def test_private_voice_isolation():
    with a.db() as c: c.execute('INSERT INTO voices VALUES (?,?,?,?)',('private-id','My voice','english',0))
    with TestClient(a.app) as c:
        assert 'private-id' not in str(c.get('/api/public/config').json())
        assert c.post('/api/public/speech',json={'text':'hello','voice':'private-id'}).status_code==422
        sign_in(c)
        assert 'private-id' in str(c.get('/api/admin/config').json())
        assert c.post('/api/admin/voices',headers={'X-Studio-Request':'1'},data={'name':'test','language':'english','consent':'false'},files={'audio':('a.wav',b'bad')}).status_code==422

def test_request_size():
    with TestClient(a.app) as c:
        assert c.post('/api/public/speech',content=b'x'*(a.MAX_BODY+1)).status_code==413

def test_busy_and_secret_not_exposed():
    with TestClient(a.app) as c:
        with a.exclusive(a.ENGINE_LOCK):
            assert c.post('/api/public/speech',json={'text':'Hello','voice':'marius'}).status_code==429
        sign_in(c)
        assert 'k'*32 not in c.get('/api/admin/config').text
        assert 'p'*32 not in c.get('/api/admin/config').text
        assert c.post('/api/admin/speech',headers={'X-Studio-Request':'1'},json={'provider':'omniroute','model':'unconfigured','input':'hello','voice':'alloy'}).status_code==422

def test_spoofed_forwarded_ip_does_not_bypass_quota():
    with TestClient(a.app) as c:
        for ip in ('1.2.3.4','5.6.7.8'):
            assert c.post('/api/public/speech',headers={'X-Forwarded-For':ip},json={'text':'Hello','voice':'marius'}).status_code==200
        assert c.post('/api/public/speech',headers={'X-Forwarded-For':'9.10.11.12'},json={'text':'Hello','voice':'marius'}).status_code==429

def test_omni_private_api():
    with TestClient(a.app) as c:
        body={'model':'remote/tts','input':'hello','voice':'alloy'}
        assert c.post('/api/private/omniroute/speech',json=body).status_code==401
        assert c.post('/api/private/omniroute/speech',json=body,headers={'Authorization':'Bearer '+'k'*32}).status_code==422


def test_username_and_session_revocation():
    with TestClient(a.app) as c:
        h={'X-Studio-Request':'1'}
        assert c.post('/api/login',json={'username':'wrong','password':'p'*32},headers=h).status_code==401
        assert c.post('/api/login',json={'username':'test-admin','password':'wrong'},headers=h).status_code==401
        sign_in(c)
        token=c.cookies.get('studio_session')
        with a.db() as db:
            row=db.execute('SELECT token_hash FROM sessions').fetchone()
            assert row['token_hash']!=token
        assert c.post('/api/logout',headers=h).status_code==200
        c.cookies.set('studio_session',token)
        assert c.get('/api/admin/config').status_code==401

def test_api_key_not_required_in_ui_and_no_secret_in_static():
    with TestClient(a.app) as c:
        sign_in(c)
        assert c.post('/api/admin/speech',headers={'X-Studio-Request':'1'},json={'model':'pocket-tts-en','input':'hello','voice':'marius'}).status_code==200
        for path in ('/admin','/static/admin.js','/api/admin/config'):
            r=c.get(path)
            assert 'k'*32 not in r.text and 'p'*32 not in r.text
        assert c.post('/api/admin/speech',headers={'Authorization':'Bearer '+'k'*32},json={'model':'pocket-tts-en','input':'hello','voice':'marius'}).status_code==200
