from fastapi import APIRouter, Request, HTTPException, Depends
from fastapi.responses import JSONResponse
from ..config import USERNAME, PASSWORD, SECURE
from ..schemas import Login
from ..repositories.storage import db
from ..security.auth import same, charge, client, session_hash, session_admin
import time, secrets
router=APIRouter()
@router.post('/api/login')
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
@router.post('/api/logout',dependencies=[Depends(session_admin)])
def logout(request:Request):
    with db() as c: c.execute('DELETE FROM sessions WHERE token_hash=?',(session_hash(request.cookies['studio_session']),))
    r=JSONResponse({'ok':True}); r.delete_cookie('studio_session',secure=SECURE,httponly=True,samesite='strict'); return r

