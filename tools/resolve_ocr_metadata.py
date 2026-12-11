"""Resolve proposed Windows OCR closure using existing uv and publisher metadata.

The loopback index serves PEP 658 metadata only. Wheel/sdist requests fail closed;
no installation, source build, SDK import, model execution or transitive artifact
acquisition is allowed. Public metadata snapshots support an offline replay.
"""
import argparse
from datetime import datetime,timezone
from email.parser import BytesParser
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import tomllib
import urllib.parse
import urllib.request

from packaging.requirements import Requirement
from packaging.markers import default_environment
from packaging.tags import sys_tags
from packaging.utils import canonicalize_name,parse_wheel_filename


TAGS=frozenset(sys_tags())


def require_metadata_url(url):
    p=urllib.parse.urlsplit(url)
    valid=(p.scheme=='https' and not p.username and not p.password and not p.query and not p.fragment and
        ((p.netloc=='pypi.org' and (re.fullmatch(r'/simple/[a-z0-9-]+/',p.path) or
            re.fullmatch(r'/pypi/[a-z0-9-]+/[a-zA-Z0-9.+!-]+/json',p.path))) or
         (p.netloc=='files.pythonhosted.org' and p.path.startswith('/packages/') and p.path.endswith('.whl.metadata'))))
    if not valid:raise ValueError('METADATA_URL_DENIED')


def compatible_wheel(filename):
    try:return bool(parse_wheel_filename(filename)[3]&TAGS)
    except ValueError:return False


class MetadataRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        require_metadata_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)


class MetadataIndex:
    def __init__(self,cache,*,offline=False):
        self.cache=cache;cache.mkdir(parents=True,exist_ok=True);self.offline=offline
        self.files={};self.projects={};self.blocked_downloads=[];self.requests=[];self.failures=[]
        # No ambient proxy credentials or additional package index.
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),MetadataRedirects())
    def fetch(self,url,limit=24_000_000):
        require_metadata_url(url);key=hashlib.sha256(url.encode()).hexdigest();p=self.cache/(key+'.body')
        if not p.exists():
            if self.offline:raise ValueError('OFFLINE_METADATA_MISSING:'+url)
            req=urllib.request.Request(url,headers={'Accept':'application/vnd.pypi.simple.v1+json','User-Agent':'FinAgent-metadata-only-resolution'})
            with self.opener.open(req,timeout=20) as response:
                require_metadata_url(response.geturl());raw=response.read(limit+1)
            if len(raw)>limit:raise ValueError('METADATA_SIZE_LIMIT')
            p.write_bytes(raw)
        raw=p.read_bytes()
        if len(raw)>limit:raise ValueError('METADATA_SIZE_LIMIT')
        self.requests.append({'url':url,'cache':p.name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
        return raw
    def project(self,name):
        name=canonicalize_name(name)
        if name not in self.projects:
            raw=json.loads(self.fetch('https://pypi.org/simple/'+name+'/'));files=[]
            for entry in raw['files']:
                if compatible_wheel(entry['filename']):
                    value=dict(entry);self.files[value['filename']]=value
                    if not value.get('yanked'):files.append(value)
            self.projects[name]=files
        return self.projects[name]
    def route(self,path):
        if re.fullmatch(r'/simple/[a-z0-9-]+/',path):
            name=path.split('/')[2];files=[]
            for original in self.project(name):
                f=dict(original);f['url']='/wheels/'+f['filename']
                # Explicit metadata availability means uv never needs archive fallback.
                f['core-metadata']=original.get('core-metadata',original.get('dist-info-metadata',True)) or True
                files.append(f)
            return json.dumps({'meta':{'api-version':'1.0'},'name':name,'files':files}).encode(),'application/vnd.pypi.simple.v1+json'
        if path.startswith('/wheels/') and path.endswith('.whl.metadata'):
            filename=path.removeprefix('/wheels/').removesuffix('.metadata');entry=self.files[filename]
            raw=self.fetch(entry['url']+'.metadata',1_000_000)
            expected=entry.get('core-metadata',entry.get('dist-info-metadata'))
            if isinstance(expected,dict) and expected.get('sha256')!=hashlib.sha256(raw).hexdigest():raise ValueError('METADATA_HASH_MISMATCH')
            # Check before serving to uv: a URL requirement could otherwise
            # escape the metadata-only index and fetch an unapproved archive.
            if any(Requirement(r).url for r in BytesParser().parsebytes(raw).get_all('Requires-Dist',[])):
                raise ValueError('DIRECT_URL_DEPENDENCY_NOT_APPROVED')
            return raw,'application/octet-stream'
        if path.endswith(('.whl','.gz','.zip')):
            self.blocked_downloads.append(path);raise ValueError('RUNTIME_DOWNLOAD_DENIED')
        raise ValueError('INDEX_ROUTE_DENIED')


def server_for(index):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                body,kind=index.route(urllib.parse.urlsplit(self.path).path)
                self.send_response(200);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            except Exception as error:
                index.failures.append({'path':self.path,'error':str(error)})
                self.send_error(403,'Metadata-only index: request denied or metadata unavailable')
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.daemon_threads=True
    return server


def validate_closure(records,roots):
    """Independently check selected versions/markers/extras against pinned metadata."""
    selected={r['name']:r for r in records};extras={};edges=[];pending=[('ROOT',Requirement(r)) for r in roots]
    processed={};environment=default_environment()
    while pending:
        parent,req=pending.pop();name=canonicalize_name(req.name)
        if req.url:raise ValueError('DIRECT_URL_DEPENDENCY_NOT_APPROVED')
        if name not in selected:raise ValueError('CLOSURE_MISSING_DEPENDENCY:'+name)
        if selected[name]['version'] not in req.specifier:raise ValueError('CLOSURE_VERSION_CONFLICT:'+name)
        if parent!='ROOT':edges.append({'from':parent,'to':name,'requirement':str(req)})
        extras.setdefault(name,set()).update(req.extras);state=frozenset(extras[name])
        if processed.get(name)==state:continue
        processed[name]=state
        for raw in selected[name]['requires_dist']:
            child=Requirement(raw)
            if child.marker is None or any(child.marker.evaluate(environment|{'extra':extra}) for extra in ('',*state)):
                pending.append((name,child))
    unreachable=sorted(set(selected)-set(processed))
    if unreachable:raise ValueError('CLOSURE_UNREACHABLE_PACKAGE:'+','.join(unreachable))
    return {'edges':edges,'active_extras':{n:sorted(v) for n,v in extras.items() if v},'unreachable_packages':unreachable,'environment':environment}


def closure_manifest(index,lock,roots,root):
    selected=dict(re.findall(r'^([a-zA-Z0-9_.-]+)==([^\s;\\]+)',lock.read_text(),re.M));records=[]
    approved=json.loads((root/'artifacts/ocr/BUNDLE_PUBLIC_METADATA.json').read_bytes())
    direct_hashes={f['filename']:f['sha256'] for name in ('paddleocr','paddlepaddle','paddlex','tesserocr') for f in approved[name]['files']}
    for name,version in selected.items():
        candidates=[f for f in index.project(name) if str(parse_wheel_filename(f['filename'])[1])==version]
        if not candidates:raise ValueError('SELECTED_WHEEL_MISSING:'+name)
        # An exact single target wheel per package; prefer the interpreter tag order.
        rank={tag:i for i,tag in enumerate(sys_tags())}
        entry=min(candidates,key=lambda f:min(rank[t] for t in parse_wheel_filename(f['filename'])[3]&TAGS))
        if name in ('paddleocr','paddlepaddle','paddlex','tesserocr') and direct_hashes.get(entry['filename'])!=entry['hashes']['sha256']:
            raise ValueError('APPROVED_DIRECT_HASH_MISMATCH')
        raw,_=index.route('/wheels/'+entry['filename']+'.metadata');meta=BytesParser().parsebytes(raw)
        if canonicalize_name(meta['Name'])!=canonicalize_name(name) or meta['Version']!=version:raise ValueError('METADATA_IDENTITY_MISMATCH')
        if any(Requirement(r).url for r in meta.get_all('Requires-Dist',[])):raise ValueError('DIRECT_URL_DEPENDENCY_NOT_APPROVED')
        release=json.loads(index.fetch('https://pypi.org/pypi/'+canonicalize_name(name)+'/'+version+'/json'))
        files=[f for f in release['urls'] if f['filename']==entry['filename']]
        if len(files)!=1 or files[0]['digests']['sha256']!=entry['hashes']['sha256']:raise ValueError('PUBLISHER_HASH_MISMATCH')
        local=root/'cache/m2-acquisition/wheels'/entry['filename']
        acquired=local.is_file() and hashlib.sha256(local.read_bytes()).hexdigest()==entry['hashes']['sha256']
        records.append({'name':canonicalize_name(name),'version':version,'filename':entry['filename'],'url':entry['url'],
            'sha256':entry['hashes']['sha256'],'bytes':files[0]['size'],'metadata_sha256':hashlib.sha256(raw).hexdigest(),
            'requires_python':meta['Requires-Python'],'requires_dist':meta.get_all('Requires-Dist',[]),
            'license_expression':meta['License-Expression'] or release['info'].get('license_expression'),
            'license_declared':meta['License'] or release['info'].get('license'),'license_files':meta.get_all('License-File',[]),
            'license_classifiers':[v for v in meta.get_all('Classifier',[]) if v.startswith('License ::')],
            'license_review':'ARCHIVE_EVIDENCE_AVAILABLE_UNAPPROVED' if acquired else 'DECLARED_METADATA_ONLY_ARCHIVE_NOT_ACQUIRED',
            'acquired_in_m2_bundle':acquired,'runtime_execution':'NOT_RUN','wheel_tags':[str(t) for t in parse_wheel_filename(entry['filename'])[3]]})
    exact='\n'.join(r['name']+'=='+r['version']+' --hash=sha256:'+r['sha256'] for r in sorted(records,key=lambda r:r['name']))+'\n'
    checked=validate_closure(records,roots)
    return {'target':'Windows AMD64 CPython3.12.10','roots':roots,'packages':records,'package_count':len(records),'closure_validation':checked,
        'proposed_download_bytes':sum(r['bytes'] for r in records),'missing_m2_bundle_packages':[r['name'] for r in records if not r['acquired_in_m2_bundle']],
        'rights_approval':False,'installed':False,'ocr_imported_executed':False,'offline_wheelhouse_complete':all(r['acquired_in_m2_bundle'] for r in records)},exact


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--offline',action='store_true');args=parser.parse_args()
    root=Path(__file__).resolve().parents[1];out=root/'artifacts/ocr/dependencies';out.mkdir(parents=True,exist_ok=True)
    if sys.version_info[:3]!=(3,12,10) or sys.platform!='win32':raise ValueError('EXACT_HOST_TARGET_REQUIRED')
    project=tomllib.loads((root/'pyproject.toml').read_text());roots=['paddleocr==3.3.2','paddlepaddle==3.2.2','paddlex[ocr-core]==3.3.13','tesserocr==2.13.0',*project['project']['dependencies']]
    source=out/'worker.in';source.write_text('\n'.join(roots)+'\n',encoding='utf8')
    index=MetadataIndex(root/'cache/m2-resolution/metadata',offline=args.offline);server=server_for(index)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    uv=shutil.which('uv')
    if uv is None:raise ValueError('PINNED_UV_UNAVAILABLE')
    lock=out/('resolved-offline.txt' if args.offline else 'resolved.txt')
    command=[uv,'--no-config','--cache-dir',str(root/'cache/m2-resolution/uv'),'pip','compile',str(source),
        '--default-index',f'http://127.0.0.1:{server.server_port}/simple/','--python',sys.executable,
        '--python-version','3.12.10','--python-platform','windows','--no-build','--no-python-downloads',
        '--prerelease','disallow','--generate-hashes','--no-header','--no-annotate','--output-file',str(lock)]
    # uv has only the loopback index. Upstream requests are separately URL-gated.
    env={k:v for k,v in os.environ.items() if not k.startswith(('UV_','PIP_')) and k not in ('PYTHONPATH','HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    env.update(UV_PYTHON_DOWNLOADS='never',NO_PROXY='127.0.0.1,localhost')
    report={'executed_at_utc':datetime.now(timezone.utc).isoformat(),'command':command,'offline_metadata_replay':args.offline,
        'main_lock_sha256':hashlib.sha256((root/'uv.lock').read_bytes()).hexdigest(),'installed':False,'runtime_archives_downloaded':False}
    try:
        done=subprocess.run(command,cwd=root,env=env,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=240)
        report.update(exit_code=done.returncode,stdout=done.stdout,stderr=done.stderr)
        if done.returncode==0:
            manifest,exact=closure_manifest(index,lock,roots,root)
            filename='CLOSURE.offline.json' if args.offline else 'CLOSURE.json'
            (out/filename).write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
            exact_path=out/('worker.offline.lock.txt' if args.offline else 'worker.lock.txt');exact_path.write_bytes(exact.encode('utf8'))
            report.update(package_count=manifest['package_count'],exact_lock_sha256=hashlib.sha256(exact.encode()).hexdigest(),offline_wheelhouse_complete=manifest['offline_wheelhouse_complete'])
    except Exception as error:report.update(exit_code=2,error=type(error).__name__+': '+str(error))
    finally:
        server.shutdown();server.server_close()
        report.update(metadata_requests=index.requests,blocked_runtime_downloads=index.blocked_downloads,metadata_failures=index.failures)
        (out/('RESOLUTION.offline.json' if args.offline else 'RESOLUTION.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
        with (out/'RESOLUTION_HISTORY.jsonl').open('a',encoding='utf8') as history:history.write(json.dumps(report)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k in ('exit_code','error','package_count','exact_lock_sha256','offline_wheelhouse_complete','blocked_runtime_downloads','metadata_failures')}))
    return report['exit_code']


if __name__=='__main__':raise SystemExit(main())
