import os, tempfile, sys
from pathlib import Path
os.environ.update(ADMIN_USERNAME='test-admin',ADMIN_API_KEY='k'*32,ADMIN_PASSWORD='p'*32,SECURE_COOKIE='false',PUBLIC_ENABLED='true',PUBLIC_DAILY_LIMIT='4',PUBLIC_CLIENT_LIMIT='2',DATA_DIR=tempfile.mkdtemp())
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import main as a
from app.providers import pocket
from app.repositories.storage import db
from app.config import MAX_BODY
from fastapi.testclient import TestClient
import pytest

@pytest.fixture(autouse=True)
def reset(monkeypatch):
    with db() as c:
        for t in ('voices','settings','quota','sessions','metrics'): c.execute('DELETE FROM '+t)
    monkeypatch.setattr(pocket,'synthesize',lambda *args,**kw:b'RIFFtestWAVE')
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
    with db() as c: c.execute('INSERT INTO voices VALUES (?,?,?,?)',('private-id','My voice','english',0))
    with TestClient(a.app) as c:
        assert 'private-id' not in str(c.get('/api/public/config').json())
        assert c.post('/api/public/speech',json={'text':'hello','voice':'private-id'}).status_code==422
        sign_in(c)
        assert 'private-id' in str(c.get('/api/admin/config').json())
        assert c.post('/api/admin/voices',headers={'X-Studio-Request':'1'},data={'name':'test','language':'english','consent':'false'},files={'audio':('a.wav',b'bad')}).status_code==422

def test_request_size():
    with TestClient(a.app) as c:
        assert c.post('/api/public/speech',content=b'x'*(MAX_BODY+1)).status_code==413

def test_busy_and_secret_not_exposed():
    with TestClient(a.app) as c:
        with pocket.exclusive(pocket.ENGINE_LOCK):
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
        with db() as conn:
            row=conn.execute('SELECT token_hash FROM sessions').fetchone()
            assert row['token_hash']!=token
        assert c.post('/api/logout',headers=h).status_code==200
        c.cookies.set('studio_session',token)
        assert c.get('/api/admin/config').status_code==401

def test_api_key_not_required_in_ui_and_no_secret_in_static():
    with TestClient(a.app) as c:
        sign_in(c)
        assert c.post('/api/admin/speech',headers={'X-Studio-Request':'1'},json={'model':'pocket-tts-en','input':'hello','voice':'marius'}).status_code==200
        for path in ('/api/admin/config',):
            r=c.get(path)
            assert 'k'*32 not in r.text and 'p'*32 not in r.text
        assert c.post('/api/admin/speech',headers={'Authorization':'Bearer '+'k'*32},json={'model':'pocket-tts-en','input':'hello','voice':'marius'}).status_code==200


def test_metrics_private_and_counted():
    with TestClient(a.app) as c:
        assert c.get('/api/admin/metrics').status_code==401
        sign_in(c)
        assert c.post('/api/admin/speech',headers={'X-Studio-Request':'1'},json={'model':'pocket-tts-en','input':'hello','voice':'marius'}).status_code==200
        data=c.get('/api/admin/metrics').json()
        assert any(e['event']=='generation_completed' and e['n']==1 for e in data['events'])
        assert 'hello' not in str(data)

def test_telemetry_opt_in_and_strict_event():
    with TestClient(a.app) as c:
        assert c.post('/api/public/events',json={'event':'page_view'}).status_code==403
        sign_in(c)
        h={'X-Studio-Request':'1'}
        assert c.put('/api/admin/settings',headers=h,json={'telemetry_enabled':True}).status_code==200
        assert c.post('/api/public/events',json={'event':'generation_completed','duration_ms':50}).status_code==204
        assert c.post('/api/public/events',json={'event':'anything'}).status_code==422
        assert c.put('/api/admin/settings',headers=h,json={'maintenance':True}).status_code==200
        assert c.post('/api/public/speech',json={'voice':'marius','text':'hello'}).status_code==403
        assert c.post('/api/public/events',json={'event':'page_view'}).status_code==403


def test_rename_voice_requires_admin_and_does_not_change_id():
    with db() as conn: conn.execute('INSERT INTO voices VALUES (?,?,?,?)',('my-id','Original','english',0))
    with TestClient(a.app) as c:
        assert c.patch('/api/admin/voices/my-id',json={'name':'New'}).status_code==401
        sign_in(c)
        h={'X-Studio-Request':'1'}
        assert c.patch('/api/admin/voices/my-id',json={'name':'New'},headers=h).status_code==200
        assert c.patch('/api/admin/voices/anna',json={'name':'New'},headers=h).status_code==404
        assert any(v['id']=='my-id' and v['name']=='New' for v in c.get('/api/admin/voices').json()['data'])


def test_omni_strategy_with_mock_upstream(monkeypatch):
    import httpx
    from app.providers import omniroute as omni
    monkeypatch.setattr(omni,'OMNI','https://router.example/v1')
    monkeypatch.setattr(omni,'OMNI_KEY','upstream-secret')
    from app.catalog import RemoteModel
    monkeypatch.setattr(omni,'REMOTE_MODELS',{'remote/tts':RemoteModel(id='remote/tts',voices=['alloy'],formats=['wav'],speed_control=False)})
    def upstream(req):
        assert str(req.url)=='https://router.example/v1/audio/speech'
        assert req.headers['Authorization']=='Bearer upstream-secret'
        return httpx.Response(200,headers={'Content-Type':'audio/wav'},content=b'RIFFtestWAVE')
    original=httpx.Client
    with TestClient(a.app) as c:
        monkeypatch.setattr(omni.httpx,'Client',lambda **kw:original(transport=httpx.MockTransport(upstream),**kw))
        r=c.post('/api/private/omniroute/speech',headers={'Authorization':'Bearer '+'k'*32},json={'model':'remote/tts','input':'hello','voice':'alloy'})
        assert r.status_code==200 and r.content==b'RIFFtestWAVE'
        assert c.post('/api/private/omniroute/speech',headers={'Authorization':'Bearer '+'k'*32},json={'model':'remote/other','input':'hello','voice':'alloy'}).status_code==422
        assert c.post('/api/private/omniroute/speech',headers={'Authorization':'Bearer '+'k'*32},json={'model':'remote/tts','input':'hello','voice':'other'}).status_code==422
        assert c.post('/api/private/omniroute/speech',headers={'Authorization':'Bearer '+'k'*32},json={'model':'remote/tts','input':'hello','voice':'alloy','response_format':'mp3'}).status_code==422
        assert c.post('/api/private/omniroute/speech',headers={'Authorization':'Bearer '+'k'*32},json={'model':'remote/tts','input':'hello','voice':'alloy','speed':1.2}).status_code==422
        cfg=c.get('/api/admin/config',headers={'Authorization':'Bearer '+'k'*32}).json()
        assert cfg['omniroute_models'][0]['voices']==['alloy']
        assert cfg['omniroute_models'][0]['speed_control'] is False
        assert 'remote/tts' not in c.get('/api/public/config').text
