import ctypes as c, time,shutil,csv,sys,os
from pathlib import Path
out=Path(sys.argv[1])
kernel=c.windll.kernel32
def stats():
    a,b,d=c.c_ulonglong(),c.c_ulonglong(),c.c_ulonglong()
    if not kernel.GetSystemTimes(c.byref(a),c.byref(b),c.byref(d)): raise OSError()
    return a.value,b.value+d.value
def mem():
    buf=(c.c_ulonglong*8)()
    buf[0]=64
    if not kernel.GlobalMemoryStatusEx(c.byref(buf)):raise OSError()
    return buf[1]-buf[2],buf[1]
idle,total=stats()
tick=time.monotonic()
with (out/'resources.csv').open('x',newline='') as f:
    w=csv.writer(f)
    w.writerow(['epoch_ms','host_cpu_pct','used_bytes','ram_bytes','E_free_bytes','C_free_bytes','collector_ms','process_cpu_s','lag_ms'])
    while not (out/'stop').exists():
        tick+=1
        time.sleep(max(0,tick-time.monotonic()))
        t=time.monotonic()
        i,v=stats()
        row=[time.time_ns()//1000000,100*(1-(i-idle)/(v-total)),*mem(),shutil.disk_usage(out).free,shutil.disk_usage('C:/').free]
        w.writerow(row+[(time.monotonic()-t)*1000,time.process_time(),(t-tick)*1000])
        f.flush()
        idle,total=i,v
