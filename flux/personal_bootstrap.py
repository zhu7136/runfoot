"""Bounded4096env pilot with selected /personal input and closed-file outputs.

Only use on the user's selected Volcengine personal-storage mount. A successful
local write is not proof that platform writeback has completed.
"""
import argparse,hashlib,json,os,re,signal,subprocess,sys,tarfile,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
INPUT=Path('/personal/pilot-inputs.tar.gz')
ARCHIVE_SHA='3c17260db38b9895f5fdc1fd2ecd17b8cb2937e120b1e3d2176a915b7221e72b'
CHECKPOINT_SHA='0b3857ecd95a59e720b56645081dbcf2e023fbf3ce977c80cdd6e63492893b5a'
START=time.time();DEADLINE=START+2400

def unpack_verified(archive,destination):
    if archive.stat().st_size!=72073778 or hashlib.sha256(archive.read_bytes()).hexdigest()!=ARCHIVE_SHA:
        raise RuntimeError('Input archive size/SHA256 mismatch')
    destination.mkdir(exist_ok=False)
    with tarfile.open(archive,'r:gz') as tar:
        members=tar.getmembers()
        if len(members)>1000 or sum(m.size for m in members)>1024**3:
            raise RuntimeError('Input expansion cap')
        if len({m.name for m in members})!=len(members): raise RuntimeError('Duplicate members')
        for member in members:
            path=Path(member.name)
            if path.is_absolute() or '..' in path.parts or member.issym() or member.islnk() or not(member.isfile() or member.isdir()):
                raise RuntimeError('Unsafe archive member')
        tar.extractall(destination,members=members)
    internal=json.loads((destination/'manifest.json').read_text())['sha256']
    if {str(p.relative_to(destination)) for p in destination.rglob('*') if p.is_file()}!=set(internal)|{'manifest.json'}:
        raise RuntimeError('Input manifest member mismatch')
    for name,digest in internal.items():
        if Path(name).is_absolute() or '..' in Path(name).parts: raise RuntimeError('Unsafe manifest path')
        if hashlib.sha256((destination/name).read_bytes()).hexdigest()!=digest: raise RuntimeError('Input member SHA256 mismatch')
    if hashlib.sha256((destination/'model_10500.pt').read_bytes()).hexdigest()!=CHECKPOINT_SHA:
        raise RuntimeError('Untrusted original checkpoint')
    return len(internal)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--expected-commit',required=True)
    parser.add_argument('--task-id',required=True)
    parser.add_argument('--num-envs',type=int,choices=[4096],default=4096)
    a=parser.parse_args()
    if not re.fullmatch(r'TASK_\d{8}_\d+',a.task_id): raise RuntimeError('Invalid task identity')
    if not re.fullmatch(r'[0-9a-f]{40}',a.expected_commit): raise RuntimeError('Invalid source identity')
    if not INPUT.is_file(): raise RuntimeError('Selected /personal input is not accessible')
    out=Path('/personal/feet10500')/a.task_id
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    def event(name,**kw):
        record={'event':name,'elapsed_s':round(time.time()-START,2),**kw}
        text=json.dumps(record)
        print(text,flush=True)
        with (out/'bootstrap-events.jsonl').open('a') as f: f.write(text+'\n')
    def status(**kw):
        with (out/'worker-status.json').open('w') as f:
            json.dump({'task_id':a.task_id,'num_envs':a.num_envs,'gpu_count':1,'worker_hard_seconds':2400,
                       'elapsed_s':round(time.time()-START,2),**kw},f,indent=2)
    child=None;success=False
    def hard_stop(signum,frame):
        if child is not None and child.poll() is None: os.killpg(child.pid,signal.SIGKILL)
        status(success=False,stage='worker_hard_deadline')
        event('worker_hard_deadline');os._exit(124)
    signal.signal(signal.SIGALRM,hard_stop);signal.alarm(2400)
    try:
        status(success=False,stage='preflight')
        event('personal_entry_started',input=str(INPUT),output=str(out),num_envs=a.num_envs)
        revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True,timeout=10).strip()
        if revision!=a.expected_commit: raise RuntimeError('Source revision mismatch')
        event('source_verified',revision=revision)
        inputs=ROOT/'verified-personal-inputs'
        count=unpack_verified(INPUT,inputs)
        assets=ROOT/'humanoid-description'
        if assets.exists() or assets.is_symlink(): raise RuntimeError('Unexpected existing robot assets')
        assets.symlink_to(inputs/'humanoid-description',target_is_directory=True)
        event('data_verified',files=count,sha256=ARCHIVE_SHA,checkpoint_sha256=CHECKPOINT_SHA)
        candidates=[Path('/isaac-sim/python.sh'),Path('/workspace/isaaclab/_isaac_sim/python.sh'),Path('/workspace/IsaacLab/_isaac_sim/python.sh')]
        launcher=next((str(p) for p in candidates if p.is_file() and os.access(p,os.X_OK)),None)
        if launcher is None: raise RuntimeError('No validated Isaac Python launcher')
        event('python_launcher_found',launcher=launcher)
        env=os.environ.copy()
        env.update(PYTHONUNBUFFERED='1',WANDB_MODE='disabled',ACCEPT_EULA='Y',PRIVACY_CONSENT='N')
        env['PYTHONPATH']=os.pathsep.join([str(ROOT/'source/limx_rl_forge'),str(ROOT/'rsl_rl_lib'),str(ROOT/'flux'),env.get('PYTHONPATH','')])
        command=[launcher,str(ROOT/'flux/pilot.py'),'--input-dir',str(inputs),'--output-dir',str(out),
                 '--worker-deadline',str(DEADLINE),'--num-envs',str(a.num_envs),'--headless','--device','cuda:0']
        log=out/'worker.log';ready=False;offset=0
        def mirror():
            nonlocal ready,offset
            with log.open() as f: f.seek(offset);text=f.read();offset=f.tell()
            if '"event": "checkpoint_loaded"' in text: ready=True
            for line in text.splitlines():
                if line.startswith('{"event":'): print(line[:5000],flush=True)
        status(success=False,stage='initializing_simulator')
        with log.open('x') as f:
            child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
            while child.poll() is None:
                mirror();now=time.time()
                if now>DEADLINE-120 or (not ready and now>START+600):
                    event('child_watchdog',stage='worker_reserve' if ready else 'initialization_timeout')
                    os.killpg(child.pid,signal.SIGTERM)
                    try: child.wait(timeout=10)
                    except subprocess.TimeoutExpired: os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=5)
                    break
                time.sleep(2)
            mirror()
        success=child.returncode==0 and (out/'completion.json').is_file()
        if hashlib.sha256(INPUT.read_bytes()).hexdigest()!=ARCHIVE_SHA: raise RuntimeError('Original input changed')
        status(success=success,stage='completed' if success else 'child_failed',child_exit_code=child.returncode,revision=revision)
        event('training_process_exited',exit_code=child.returncode,success=success)
    except Exception as exc:
        if child is not None and child.poll() is None: os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=5)
        # Only our own narrow error message, not arbitrary environment/SDK dumps.
        message=str(exc) if isinstance(exc,RuntimeError) else 'See local worker.log; '+type(exc).__name__
        with (out/'bootstrap-error.json').open('w') as f: json.dump({'error_type':type(exc).__name__,'message':message},f)
        status(success=False,stage='bootstrap_failed',error_type=type(exc).__name__)
        event('bootstrap_failed',error_type=type(exc).__name__)
    finally:
        signal.alarm(0)
        event('output_files_closed',output=str(out),platform_writeback_verified=False)
    return 0 if success else 1

if __name__=='__main__': raise SystemExit(main())
