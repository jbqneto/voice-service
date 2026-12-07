import sqlite3
from contextlib import contextmanager
from ..config import DATA, PUBLIC_DEFAULT
@contextmanager
def db():
    c=sqlite3.connect(DATA/'studio.sqlite3',timeout=5); c.row_factory=sqlite3.Row
    try:
        with c: yield c
    finally: c.close()
with db() as c:
    c.executescript('''CREATE TABLE IF NOT EXISTS voices(id TEXT PRIMARY KEY,name TEXT,language TEXT,created INTEGER); CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT); CREATE TABLE IF NOT EXISTS quota(bucket TEXT PRIMARY KEY,n INTEGER); CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,expires INTEGER);''')

def enabled():
    with db() as c: r=c.execute("SELECT value FROM settings WHERE key='public'").fetchone()
    return r['value']=='1' if r else PUBLIC_DEFAULT


with db() as c:
    c.execute("CREATE TABLE IF NOT EXISTS metrics(day TEXT, scope TEXT, provider TEXT, event TEXT, n INTEGER NOT NULL, total_ms INTEGER NOT NULL, PRIMARY KEY(day,scope,provider,event))")

def setting(key, default=False):
    with db() as c: row=c.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
    return row['value']=='1' if row else default

def set_settings(values):
    with db() as c:
        c.executemany('INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', [(k,'1' if v else '0') for k,v in values.items() if v is not None])
