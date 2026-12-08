"""Credential-free, bounded Git input and private full-log result transport.

Result chunks contain model bytes, not secrets. Recover before log redaction;
never publish the raw platform log. A complete hash-checked stream is required.
"""
import base64,hashlib,json,re,tarfile
from pathlib import Path

PREFIX='ARIA_RESULT_V1:'
MAX_RESULT=16*1024*1024
CHUNK=4096

def sha(data): return hashlib.sha256(data).hexdigest()

def reconstruct(directory,manifest_sha,destination):
    directory=Path(directory);destination=Path(destination)
    raw=(directory/'manifest.json').read_bytes()
    if sha(raw)!=manifest_sha: raise ValueError('Input manifest digest mismatch')
    m=json.loads(raw)
    names=[p['name'] for p in m['parts']]
    if len(set(names))!=len(names) or not 1<=len(names)<=8: raise ValueError('Bad part count')
    if set(p.name for p in directory.iterdir())!=set(names+['manifest.json']): raise ValueError('Unexpected input files')
    if not 0<m['bytes']<=100*1024*1024: raise ValueError('Input size cap')
    destination.parent.mkdir(parents=True,exist_ok=True)
    full=hashlib.sha256();total=0
    with destination.open('xb') as out:
        for i,p in enumerate(m['parts']):
            name=p['name']
            if name!=f'part-{i:03d}.bin': raise ValueError('Input ordering/name mismatch')
            f=directory/name
            if f.is_symlink() or not f.is_file() or f.stat().st_size!=p['bytes'] or p['bytes']>48*1024*1024:
                raise ValueError('Unsafe input part')
            data=f.read_bytes()
            if data.startswith(b'version https://git-lfs.github.com/spec/v1') or sha(data)!=p['sha256']:
                raise ValueError('Input part digest mismatch')
            out.write(data);full.update(data);total+=len(data)
    if total!=m['bytes'] or full.hexdigest()!=m['sha256']: raise ValueError('Full input digest mismatch')
    return m

def package_results(directory,destination):
    """Only one resumable checkpoint and explicit metadata; no arbitrary logs."""
    directory=Path(directory)
    names=['completion.json','worker-status.json','bootstrap-error.json','events.jsonl','updates.jsonl','evaluations.jsonl']
    checkpoint=next((n for n in ['final_checkpoint.pt','latest.pt'] if (directory/n).is_file()),None)
    if checkpoint: names.append(checkpoint)
    with tarfile.open(destination,'w:gz') as tar:
        for name in names:
            f=directory/name
            if f.exists():
                if f.is_symlink() or not f.is_file(): raise ValueError('Unsafe result file')
                if f.stat().st_size>12*1024*1024: raise ValueError('Result member too large')
                tar.add(f,arcname=name,recursive=False)
    if Path(destination).stat().st_size>MAX_RESULT: raise ValueError('Result bundle cap exceeded')

def emit_result(path,commit,task_id,stream):
    data=Path(path).read_bytes()
    if not data or len(data)>MAX_RESULT: raise ValueError('Result size cap')
    count=(len(data)+CHUNK-1)//CHUNK;digest=sha(data)
    def emit(d): stream.write(PREFIX+json.dumps(d,separators=(',',':'))+'\n');stream.flush()
    emit({'kind':'begin','sha256':digest,'bytes':len(data),'count':count,'commit':commit,'task_id':task_id})
    for i in range(count):
        part=data[i*CHUNK:(i+1)*CHUNK]
        emit({'kind':'chunk','index':i,'sha256':sha(part),'data':base64.b64encode(part).decode()})
    emit({'kind':'end','sha256':digest,'count':count})

def recover_result(text,expected_commit,expected_task):
    decoder=json.JSONDecoder();events=[]
    for match in re.finditer(re.escape(PREFIX),text):
        try: event,_=decoder.raw_decode(text[match.end():])
        except ValueError: raise ValueError('Truncated result event') from None
        events.append(event)
    if not events or events[0].get('kind')!='begin' or events[-1].get('kind')!='end': raise ValueError('Incomplete result')
    begin,end=events[0],events[-1]
    if begin['commit']!=expected_commit or begin['task_id']!=expected_task: raise ValueError('Result identity mismatch')
    if not 0<begin['bytes']<=MAX_RESULT or begin['count']!=(begin['bytes']+CHUNK-1)//CHUNK:
        raise ValueError('Invalid result size')
    if len(events)!=begin['count']+2: raise ValueError('Missing/extra result chunks')
    pieces=[]
    for i,event in enumerate(events[1:-1]):
        if event.get('kind')!='chunk' or event['index']!=i: raise ValueError('Chunk ordering/duplicate')
        part=base64.b64decode(event['data'],validate=True)
        if len(part)>CHUNK or sha(part)!=event['sha256']: raise ValueError('Chunk checksum')
        pieces.append(part)
    result=b''.join(pieces)
    if (len(result)!=begin['bytes'] or sha(result)!=begin['sha256'] or
            end['sha256']!=begin['sha256'] or end['count']!=begin['count']): raise ValueError('Result checksum')
    return result