"""Manual acquisition/inspection only. Never installs/imports SDKs or loads models."""
import hashlib
import json
import argparse
from pathlib import Path
import urllib.request
import zipfile


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--verify-only',action='store_true');args=parser.parse_args()
    root=Path(__file__).resolve().parents[1];art=root/'artifacts/ocr';cache=root/'cache/m2-acquisition'
    authority=json.loads((art/'ACQUISITION_AUTHORITY.json').read_text())
    if authority['scope']!='acquisition_only_no_install_no_execution':raise ValueError('ACQUISITION_AUTHORITY_SCOPE')
    approved=root/authority.get('proposal_path','artifacts/ocr/BUNDLE_PROPOSAL.md')
    if not approved.resolve().is_relative_to(art.resolve()) or hashlib.sha256(approved.read_bytes()).hexdigest()!=authority['proposal_sha256']:raise ValueError('APPROVED_PROPOSAL_HASH_MISMATCH')
    if authority.get('approved_metadata_sha256')!=hashlib.sha256((art/'BUNDLE_PUBLIC_METADATA.json').read_bytes()).hexdigest():raise ValueError('APPROVED_METADATA_HASH_MISMATCH')
    metadata=json.loads((art/'BUNDLE_PUBLIC_METADATA.json').read_text());plan=[]
    for name in ('paddleocr','paddlepaddle','paddlex','tesserocr'):
        for f in metadata[name]['files']:plan.append((f['url'],cache/'wheels'/f['filename'],f['sha256'],None,f['bytes']))
    for key,repo in [('detector','PP-OCRv5_mobile_det'),('recognizer','latin_PP-OCRv5_mobile_rec')]:
        entry=metadata[key]
        for f in entry['files']:
            if f['rfilename'] not in ('inference.pdiparams','inference.json','inference.yml','config.json','README.md'):continue
            plan.append(('https://huggingface.co/PaddlePaddle/'+repo+'/resolve/'+entry['revision']+'/'+f['rfilename']+'?download=true',
                cache/key/f['rfilename'],f.get('lfs',{}).get('sha256'),None if 'lfs' in f else f['blobId'],f['size']))
    entry=metadata['tessdata']
    for f in entry['files']:plan.append(('https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/'+entry['revision']+'/'+f['path'],cache/'tessdata'/f['path'],None,f['sha'],f['size']))
    previous=json.loads((art/'ACQUISITION_ONLY_INVENTORY.json').read_text()) if (art/'ACQUISITION_ONLY_INVENTORY.json').exists() else {}
    report={'prior_failures':previous.get('prior_failures',[])+previous.get('failures',[]),'authority':authority,'installed':False,'executed':False,'files':[],'failures':[],'licenses':[],'native_binaries':[],'package_metadata':[]}
    def checkpoint():(art/'ACQUISITION_ONLY_INVENTORY.json').write_text(json.dumps(report,indent=2,ensure_ascii=True)+'\n',encoding='utf-8')
    for url,path,sha,git,size in plan:
        path.parent.mkdir(parents=True,exist_ok=True)
        def verify():
            if not path.is_file() or path.stat().st_size!=size:return False
            h=hashlib.sha256();g=hashlib.sha1(b'blob '+str(size).encode()+b'\0')
            with path.open('rb') as stream:
                for block in iter(lambda:stream.read(65536),b''):h.update(block);g.update(block)
            return (not sha or h.hexdigest()==sha) and (not git or g.hexdigest()==git)
        # A mismatched existing artifact is evidence, never silently overwritten
        # or retried from a different source. Missing files can be verified only.
        if path.exists() and not verify():
            report['failures'].append({'url':url,'error':'ARTIFACT_HASH_OR_SIZE_MISMATCH_STOPPED'});checkpoint();continue
        if not verify() and args.verify_only:
            report['failures'].append({'url':url,'error':'ARTIFACT_MISSING_NOT_ACQUIRED'});checkpoint();continue
        if not verify() and any(path.relative_to(root).as_posix().startswith(prefix) for prefix in authority.get('acquisition_holds',[])):
            report['failures'].append({'url':url,'error':'ARTIFACT_ACQUISITION_HELD_FOR_REVIEW'});checkpoint();continue
        if not verify():
            for attempt in range(1):
                try:
                    fetch_url=url.replace('/resolve/','/raw/').split('?')[0] if git and 'huggingface.co' in url else url
                    request=urllib.request.Request(fetch_url,headers={'User-Agent':'FinAgent-approved-acquisition-only'})
                    with urllib.request.urlopen(request,timeout=20) as response,path.open('wb') as stream:
                        count=0
                        while True:
                            block=response.read(65536)
                            if not block:break
                            count+=len(block)
                            if count>size:raise ValueError('SIZE_LIMIT')
                            stream.write(block)
                    if not verify():raise ValueError('ARTIFACT_HASH_MISMATCH')
                    break
                except Exception as error:
                    report['failures'].append({'url':url,'attempt':attempt+1,'error':type(error).__name__+': '+str(error)});checkpoint()
        if verify():report['files'].append({'url':url,'path':path.relative_to(root).as_posix(),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'bytes':size,'git_blob':git})
        checkpoint()
    for wheel in (cache/'wheels').glob('*.whl'):
        if not any(r['path']==wheel.relative_to(root).as_posix() for r in report['files']):continue
        with zipfile.ZipFile(wheel) as z:
            for f in z.infolist():
                lower=f.filename.lower()
                if lower.endswith(('.pyd','.dll')):
                    h=hashlib.sha256()
                    with z.open(f) as stream:
                        for block in iter(lambda:stream.read(65536),b''):h.update(block)
                    report['native_binaries'].append({'wheel':wheel.name,'path':f.filename,'sha256':h.hexdigest(),'bytes':f.file_size})
                elif not f.is_dir() and f.file_size<=2_000_000 and any(s in lower for s in ('license','notice','copying')):
                    data=z.read(f);report['licenses'].append({'wheel':wheel.name,'path':f.filename,'sha256':hashlib.sha256(data).hexdigest(),'text':data.decode('utf-8',errors='replace')})
                elif lower.endswith('.dist-info/metadata'):report['package_metadata'].append({'wheel':wheel.name,'text':z.read(f).decode('utf-8')})
    report['all_verified']=len(report['files'])==len(plan);checkpoint()
    print(json.dumps({'verified_files':len(report['files']),'planned_files':len(plan),'all_verified':report['all_verified'],'download_failures_recorded':len(report['failures']),'installed':False,'executed':False}))
    return 0 if report['all_verified'] else 1


if __name__=='__main__':raise SystemExit(main())
