"""Single-GPU bounded pilot: Git-sharded inputs, credential-free result stream.

Full-log result transport is CPU-tested, not yet proven on this Flux worker.
No account credential, signed URL, or private parameter file is required.
"""
import argparse,hashlib,json,os,signal,subprocess,sys,tarfile,time
from pathlib import Path
from file_transport import reconstruct,package_results,emit_result

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/feet10500'
START=time.time();DEADLINE=START+2400

def event(name,**kw): print(json.dumps({'event':name,'elapsed_s':round(time.time()-START,2),**kw}),flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--expected-commit',required=True)
    p.add_argument('--manifest-sha',required=True)
    p.add_argument('--task-id',required=True)
    p.add_argument('--num-envs',type=int,choices=[4096],default=4096)
    a=p.parse_args()
    OUT.mkdir(parents=True,exist_ok=False)
    child=None;success=False
    def hard_stop(signum,frame):
        if child is not None and child.poll() is None: os.killpg(child.pid,signal.SIGKILL)
        event('worker_hard_deadline');os._exit(124)
    signal.signal(signal.SIGALRM,hard_stop);signal.alarm(2400)
    try:
        revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True,timeout=10).strip()
        if revision!=a.expected_commit: raise RuntimeError('Source revision mismatch')
        event('preflight',revision=revision,num_envs=a.num_envs,hard_seconds=2400,training_max_seconds=1500,max_updates=500)
        archive=ROOT/'reconstructed-inputs.tar.gz'
        manifest=reconstruct(ROOT/'flux/inputs/feet10500',a.manifest_sha,archive)
        inputs=ROOT/'verified-inputs';inputs.mkdir(exist_ok=False)
        with tarfile.open(archive,'r:gz') as tar:
            members=tar.getmembers()
            if sum(m.size for m in members)>1024*1024*1024: raise RuntimeError('Expanded input cap')
            names=[m.name for m in members]
            if len(set(names))!=len(names): raise RuntimeError('Duplicate archive members')
            for m in members:
                q=Path(m.name)
                if q.is_absolute() or '..' in q.parts or m.issym() or m.islnk() or not(m.isfile() or m.isdir()):
                    raise RuntimeError('Unsafe input archive')
            tar.extractall(inputs,members=members)
        internal=json.loads((inputs/'manifest.json').read_text())['sha256']
        if {str(f.relative_to(inputs)) for f in inputs.rglob('*') if f.is_file()}!=set(internal)|{'manifest.json'}:
            raise RuntimeError('Unexpected extracted files')
        for rel,digest in internal.items():
            if Path(rel).is_absolute() or '..' in Path(rel).parts: raise RuntimeError('Unsafe manifest path')
            if hashlib.sha256((inputs/rel).read_bytes()).hexdigest()!=digest: raise RuntimeError('Input member checksum')
        assets=ROOT/'humanoid-description'
        if assets.exists() or assets.is_symlink(): raise RuntimeError('Unexpected existing robot assets')
        assets.symlink_to(inputs/'humanoid-description',target_is_directory=True)
        event('data_verified',bytes=manifest['bytes'],files=len(internal),sha256=manifest['sha256'])
        candidates=[Path('/isaac-sim/python.sh'),Path('/workspace/isaaclab/_isaac_sim/python.sh'),Path('/workspace/IsaacLab/_isaac_sim/python.sh')]
        launcher=next((str(x) for x in candidates if x.is_file() and os.access(x,os.X_OK)),None)
        if launcher is None: raise RuntimeError('No validated Isaac Python launcher')
        event('python_launcher_found',launcher=launcher)
        env=os.environ.copy()
        env.update(PYTHONUNBUFFERED='1',WANDB_MODE='disabled',ACCEPT_EULA='Y',PRIVACY_CONSENT='N')
        env['PYTHONPATH']=os.pathsep.join([str(ROOT/'source/limx_rl_forge'),str(ROOT/'rsl_rl_lib'),str(ROOT/'flux'),env.get('PYTHONPATH','')])
        command=[launcher,str(ROOT/'flux/pilot.py'),'--input-dir',str(inputs),'--worker-deadline',str(DEADLINE),
                 '--num-envs',str(a.num_envs),'--headless','--device','cuda:0']
        log=OUT/'worker.log'
        with log.open('x') as stream:
            child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
            offset=0;ready=False
            def mirror():
                nonlocal offset,ready
                with log.open() as reader:
                    reader.seek(offset);chunk=reader.read();offset=reader.tell()
                if '"event": "checkpoint_loaded"' in chunk: ready=True
                for line in chunk.splitlines():
                    if line.startswith('{"event":'): print(line[:5000],flush=True)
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
        success=child.returncode==0 and (OUT/'completion.json').is_file()
        (OUT/'worker-status.json').write_text(json.dumps({'child_exit_code':child.returncode,'elapsed_s':time.time()-START,
            'revision':revision,'task_id':a.task_id,'num_envs':a.num_envs,'worker_hard_seconds':2400,'gpu_count':1,'success':success},indent=2))
        event('training_process_exited',exit_code=child.returncode,success=success)
    except Exception as exc:
        event('bootstrap_failed',error_type=type(exc).__name__)
        (OUT/'bootstrap-error.json').write_text(json.dumps({'error_type':type(exc).__name__}))
        if child is not None and child.poll() is None: os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=5)
    finally:
        result=ROOT/'pilot-results-log.tar.gz'
        package_results(OUT,result)
        emit_result(result,a.expected_commit,a.task_id,sys.stdout)
        event('result_stream_complete',sha256=hashlib.sha256(result.read_bytes()).hexdigest(),bytes=result.stat().st_size)
        signal.alarm(0)
    return 0 if success else 1

if __name__=='__main__':
    try: raise SystemExit(main())
    except Exception as exc: event('entrypoint_failed',error_type=type(exc).__name__);raise SystemExit(1)