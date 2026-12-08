"""Flux gm-run entrypoint: hard-capped worker; no broad service credentials.

Only two short-lived, single-object signed URLs are supplied as private task parameters.
They are never logged. No arbitrary commands from the downloaded input bundle.
"""
import argparse,hashlib,json,os,signal,subprocess,sys,tarfile,time,urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/feet10500'
OUT.mkdir(parents=True,exist_ok=True)
START=time.time()
DEADLINE=START+2400

def event(name,**kw): print(json.dumps({'event':name,'elapsed_s':round(time.time()-START,2),**kw}),flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--input-url')
    p.add_argument('--input-sha256')
    p.add_argument('--output-url')
    p.add_argument('--output-headers-b64')
    p.add_argument('--transfer-file',help='Private Flux parameter file, relative to this repository root')
    p.add_argument('--expected-commit',required=True)
    a=p.parse_args()
    import base64
    if a.transfer_file:
        path=(ROOT/a.transfer_file).resolve()
        if ROOT.resolve() not in path.parents: raise RuntimeError('Transfer file must be inside repository')
        transfer=json.loads(path.read_text())
        if set(transfer)!={'input_url','input_sha256','output_url','output_headers'}:
            raise RuntimeError('Unexpected transfer file schema')
        a.input_url=transfer['input_url'];a.input_sha256=transfer['input_sha256']
        a.output_url=transfer['output_url']
        a.output_headers_b64=base64.urlsafe_b64encode(json.dumps(transfer['output_headers']).encode()).decode()
    if not all([a.input_url,a.input_sha256,a.output_url,a.output_headers_b64]):
        raise RuntimeError('Missing private transfer configuration')
    if not (a.input_url.startswith('https://') and a.output_url.startswith('https://')):
        raise RuntimeError('HTTPS file-scoped transfers required')
    headers=json.loads(base64.urlsafe_b64decode(a.output_headers_b64).decode())
    if any(k.lower() in ['authorization','x-api-key'] for k in headers):
        raise RuntimeError('Broad authentication header not allowed in signed-URL transfer')
    child=None
    # This guard covers download/setup/children/package/upload, not provider provisioning.
    def hard_stop(signum,frame):
        if child is not None and child.poll() is None: os.killpg(child.pid,signal.SIGKILL)
        event('worker_hard_deadline')
        os._exit(124)
    signal.signal(signal.SIGALRM,hard_stop)
    signal.alarm(2400)
    try:
        revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True,timeout=10).strip()
        if revision!=a.expected_commit: raise RuntimeError('Git revision changed; refuse mutable branch')
        event('preflight',revision=revision,hard_seconds=2400,training_max_seconds=1500,max_updates=500)
        archive=ROOT/'pilot-inputs.tar.gz'
        # Download retries are disabled; do not print signed URLs on exceptions.
        with urllib.request.urlopen(a.input_url,timeout=60) as src,archive.open('wb') as dst:
            total=0
            while True:
                b=src.read(1024*1024)
                if not b: break
                dst.write(b);total+=len(b)
                if total>500*1024*1024: raise RuntimeError('Input archive exceeds size budget')
        if hashlib.sha256(archive.read_bytes()).hexdigest()!=a.input_sha256: raise RuntimeError('Input digest mismatch')
        inputs=ROOT/'private-inputs';inputs.mkdir(exist_ok=True)
        with tarfile.open(archive,'r:gz') as tar:
            members=tar.getmembers()
            if sum(m.size for m in members)>1024*1024*1024: raise RuntimeError('Expanded input too large')
            for m in members:
                path=Path(m.name)
                if path.is_absolute() or '..' in path.parts or m.issym() or m.islnk() or not (m.isfile() or m.isdir()):
                    raise RuntimeError('Unsafe input archive entry')
            tar.extractall(inputs,members=members)
        manifest=json.loads((inputs/'manifest.json').read_text())
        for rel,digest in manifest['sha256'].items():
            if Path(rel).is_absolute() or '..' in Path(rel).parts: raise RuntimeError('Unsafe manifest path')
            if hashlib.sha256((inputs/rel).read_bytes()).hexdigest()!=digest: raise RuntimeError('Input asset mismatch')
        assets=ROOT/'humanoid-description'
        if assets.exists(): raise RuntimeError('Unexpected preexisting robot assets')
        assets.symlink_to(inputs/'humanoid-description',target_is_directory=True)
        event('data_verified',bytes=total,files=len(manifest['sha256']))
        # Discover only documented application launchers; never inspect runtime/control-plane paths.
        candidates=[Path('/isaac-sim/python.sh'),Path('/workspace/isaaclab/_isaac_sim/python.sh'),Path('/workspace/IsaacLab/_isaac_sim/python.sh')]
        launcher=next((str(x) for x in candidates if x.is_file() and os.access(x,os.X_OK)),None)
        if launcher is None: raise RuntimeError('No validated Isaac Python launcher found')
        event('python_launcher_found',launcher=launcher)
        env=os.environ.copy()
        env.update(PYTHONUNBUFFERED='1',WANDB_MODE='disabled',ACCEPT_EULA='Y',PRIVACY_CONSENT='N')
        env['PYTHONPATH']=os.pathsep.join([str(ROOT/'source/limx_rl_forge'),str(ROOT/'rsl_rl_lib'),str(ROOT/'flux'),env.get('PYTHONPATH','')])
        log=OUT/'worker.log'
        # Keep logs in a file plus mirror line-by-line with no credentials in command.
        command=[launcher,str(ROOT/'flux/pilot.py'),'--input-dir',str(inputs),'--worker-deadline',str(DEADLINE),
                 '--num-envs','256','--headless','--device','cuda:0']
        with log.open('w') as stream:
            child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
            offset=0; ready=False
            while child.poll() is None:
                now=time.time()
                if now>DEADLINE-110 or (not ready and now>START+600):
                    event('child_watchdog',stage='worker_reserve' if ready else 'initialization_timeout')
                    os.killpg(child.pid,signal.SIGTERM)
                    try: child.wait(timeout=10)
                    except subprocess.TimeoutExpired: os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=5)
                    break
                with log.open() as reader:
                    reader.seek(offset)
                    chunk=reader.read();offset=reader.tell()
                if '"event": "checkpoint_loaded"' in chunk: ready=True
                # Suppress arbitrary framework noise; mirror our compact event records only.
                for line in chunk.splitlines():
                    if line.startswith('{"event":'): print(line[:5000],flush=True)
                time.sleep(2)
        event('training_process_exited',exit_code=child.returncode)
        status={'child_exit_code':child.returncode,'elapsed_s':time.time()-START,'revision':revision,
                'worker_hard_seconds':2400,'gpu_count':1}
        (OUT/'worker-status.json').write_text(json.dumps(status,indent=2))
    except Exception as exc:
        # Never print exception messages which may contain a signed URL.
        event('bootstrap_failed',error_type=type(exc).__name__)
        (OUT/'bootstrap-error.json').write_text(json.dumps({'error_type':type(exc).__name__}))
        if child is not None and child.poll() is None:
            os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=5)
    finally:
        result=ROOT/'pilot-results.tar.gz'
        with tarfile.open(result,'w:gz') as tar:
            for f in sorted(OUT.rglob('*')):
                if f.is_file(): tar.add(f,arcname=str(f.relative_to(OUT)),recursive=False)
        if result.stat().st_size>150*1024*1024: raise RuntimeError('Result archive too large')
        # One bounded PUT, file-specific signed permission, no account key on worker.
        request=urllib.request.Request(a.output_url,data=result.read_bytes(),headers=headers,method='PUT')
        with urllib.request.urlopen(request,timeout=max(1,min(60,DEADLINE-time.time()-2))) as response:
            if response.status not in [200,201,204]: raise RuntimeError('Result upload failed')
        event('output_uploaded',sha256=hashlib.sha256(result.read_bytes()).hexdigest(),bytes=result.stat().st_size)
        event('entrypoint_complete',elapsed_s=round(time.time()-START,2))
        signal.alarm(0)
    completion=OUT/'completion.json'
    return 0 if completion.exists() else 1

if __name__=='__main__':
    try: raise SystemExit(main())
    except Exception as exc:
        event('entrypoint_failed',error_type=type(exc).__name__)
        raise SystemExit(1)