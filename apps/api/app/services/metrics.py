import os, time, resource
from datetime import datetime, timezone, timedelta
from pathlib import Path
from ..repositories.storage import db


def record(scope, provider, event, duration_ms=0):
    day=datetime.now(timezone.utc).date().isoformat()
    cutoff=(datetime.now(timezone.utc).date()-timedelta(days=90)).isoformat()
    with db() as c:
        c.execute('INSERT INTO metrics VALUES (?,?,?,?,1,?) ON CONFLICT(day,scope,provider,event) DO UPDATE SET n=n+1,total_ms=total_ms+excluded.total_ms',(day,scope,provider,event,int(duration_ms)))
        c.execute('DELETE FROM metrics WHERE day<?',(cutoff,))


def summary():
    cutoff=(datetime.now(timezone.utc).date()-timedelta(days=6)).isoformat()
    with db() as c:
        rows=[dict(r) for r in c.execute('SELECT * FROM metrics WHERE day>=? ORDER BY day',(cutoff,))]
    return rows


def read_number(path):
    try:
        value=Path(path).read_text().strip()
        return int(value) if value!='max' else None
    except (OSError,ValueError): return None


def resources():
    cpu=None
    try:
        quota,period=Path('/sys/fs/cgroup/cpu.max').read_text().split()
        cpu=float(quota)/float(period) if quota!='max' else None
    except (OSError,ValueError): pass
    return {'memory_bytes':read_number('/sys/fs/cgroup/memory.current'), 'memory_limit_bytes':read_number('/sys/fs/cgroup/memory.max'), 'cpu_limit':cpu, 'process_cpu_seconds':round(time.process_time(),2), 'process_peak_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024}
