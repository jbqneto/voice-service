import os, time, hmac, hashlib, ipaddress
from datetime import datetime, timezone
from fastapi import Request, HTTPException
from ..config import SESSION, KEY
from ..repositories.storage import db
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

