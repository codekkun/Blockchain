import subprocess as sp,json,time

def docker(*args):
    return sp.check_output(['docker',*args],timeout=10).decode().strip()

def inspect(name):
    x=json.loads(docker('inspect',name))[0]
    assert name=='fcfresh-orderer.example.com' and x['Config']['Labels']['com.docker.compose.project']=='fcfresh' and x['State']['Running']
    return {k:x['HostConfig'][k] for k in ['CpuQuota','CpuPeriod','CpusetCpus','NanoCpus','Memory']}

def sample(name,q):
    lines=docker('exec',name,'cat','/sys/fs/cgroup/cpu.max','/sys/fs/cgroup/cpuset.cpus.effective','/sys/fs/cgroup/cpu.stat').splitlines()
    assert lines[:2]==[f'{q} 100000','2'],lines
    return dict(epoch_ms=time.time_ns()//1000000,quota_us=q,period_us=100000,cpu=2,**{k:int(v) for k,v in (l.split() for l in lines[2:])})

def verify(name,q):
    h=inspect(name)
    assert (h['CpuQuota'],h['CpuPeriod'],h['CpusetCpus'],h['NanoCpus'])==(q,100000,'2',0)
    return dict(host=h,cgroup=sample(name,q))
