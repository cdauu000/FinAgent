"""Manual bounded actual Tesseract qualification on existing authored fixtures."""
from datetime import datetime,timezone
import argparse
import subprocess
import zipfile
import json
from pathlib import Path
import shutil
import time
import uuid
import sys

from finagent.contracts.execution import AttemptRef,Deadline,ExecutionContext,ResourceBudget
from finagent.contracts.native import NativeLimits,WorkerRequest,LocaleProfile
from finagent.contracts.ocr import OcrInstallation,OcrInstalledFile,OcrItem
from finagent.contracts.geometry import Box
from finagent.local_store import BlobStore,ControlledAuthorizer,Ingestor,JobStore,SyntheticCatalog,digest
from finagent.native_service import NativeService
from finagent.ocr_coordinator import OcrCoordinator
from finagent.ocr_resources import LocalOcrResources
from finagent.ocr_worker import OcrWorker
from finagent.registry import load_registry_json,bundle_digest
from finagent.windows_worker import NativeWorker


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--psm',type=int,choices=(6,7,10,13));parser.add_argument('--only',choices=('dash','blank','amount','batch','vietnamese','negative','code','ratio','zero','noise','clipped','minus','plus','digits','signedratio'));parser.add_argument('--engine',choices=('tesseract','paddle'),default='tesseract');parser.add_argument('--sync-code',action='store_true');parser.add_argument('--variant',choices=('raw','clean','both'),default='both');parser.add_argument('--external-synthetic-root',action='store_true');parser.add_argument('--worker-python',default='cache/m2-worker-fresh/Scripts/python.exe');args=parser.parse_args()
    paddle=args.engine=='paddle'
    root=Path(__file__).resolve().parents[1];art=root/'artifacts/ocr'
    worker_python=(root/args.worker_python).resolve(strict=True)
    if not worker_python.is_relative_to(root) or worker_python.name.lower()!='python.exe':raise ValueError('WORKER_INTERPRETER_OUTSIDE_WORKSPACE')
    worker_site=worker_python.parent.parent/'Lib/site-packages'
    if args.sync_code:
        wheel_dir=root/'cache/m2-acquisition'/('project-capability-'+uuid.uuid4().hex)
        command=['uv','--no-config','--cache-dir','cache/uv','build','--wheel','--offline','--no-build-isolation','--python',str(root/'.venv/Scripts/python.exe'),'--out-dir',str(wheel_dir)]
        completed=subprocess.run(command,cwd=root,capture_output=True,text=True,encoding='utf8',errors='replace')
        build_record={'command':command,'exit_code':completed.returncode,'stdout':completed.stdout,'stderr':completed.stderr}
        (art/'CAPABILITY_OWN_BUILD.json').write_text(json.dumps(build_record,indent=2)+'\n',encoding='utf8')
        with (art/'CAPABILITY_BUILD_HISTORY.jsonl').open('a',encoding='utf8') as history:history.write(json.dumps(build_record)+'\n')
        if completed.returncode:raise RuntimeError('OWN_CODE_BUILD_FAILED')
        wheel=wheel_dir/'finagent-0.1.0-py3-none-any.whl';site=worker_site
        with zipfile.ZipFile(wheel) as archive:
            for name in archive.namelist():
                if not name.startswith(('finagent/','finagent-0.1.0.dist-info/')) or '..' in Path(name).parts:raise ValueError('OWN_WHEEL_PATH')
                target=site/name;data=archive.read(name)
                if not target.exists() or target.read_bytes()!=data:target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
            if any((site/n).read_bytes()!=archive.read(n) for n in archive.namelist()):raise ValueError('OWN_CODE_BYTES')
        (art/'CAPABILITY_OWN_SYNC.json').write_text(json.dumps({'command':command,'exit':0,'wheel':wheel.relative_to(root).as_posix(),'wheel_sha256':digest(wheel.read_bytes()),'all_member_bytes_verified':True},indent=2)+'\n',encoding='utf8')
    if json.loads((art/'NATIVE_RIGHTS_REVIEW.json').read_bytes())['status']!='OWNER_APPROVED_INTERNAL_SYNTHETIC_UNMODIFIED_USE':raise ValueError('OWNER_TERMS_PENDING')
    if json.loads((art/'TESSERACT_INSTALL_GATE.json').read_bytes())['status']!='PASS_TESSERACT_SUBSET_ONLY':raise ValueError('INSTALL_GATE_BLOCKED')
    if paddle and not (art/'PADDLE_CAPABILITY_INSTALL_GATE.json').exists():raise ValueError('PADDLE_GATE_MISSING')
    engine_id='paddle-mobile' if paddle else 'tesseract-vie-eng';installation_id='paddle-numeric' if paddle else 'tess-synthetic'
    runtime_base=root/'cache/m2-qualification'
    if args.external_synthetic_root:
        authority=json.loads((art/'CAPABILITY_STORAGE_AUTHORITY.json').read_bytes())
        if authority.get('status')!='OWNER_APPROVED_SYNTHETIC_ONLY':raise ValueError('SYNTHETIC_STORAGE_NOT_AUTHORIZED')
        runtime_base=Path(authority['runtime_root'])
        if runtime_base!=Path('C:/Users/ADMIN/AppData/Local/FinAgent/M2Synthetic'):raise ValueError('UNEXPECTED_STORAGE_ROOT')
        runtime_base.mkdir(parents=True,exist_ok=True)
        if runtime_base.resolve()!=runtime_base.absolute():raise ValueError('STORAGE_REPARSE_ESCAPE')
    runroot=runtime_base/('run-'+uuid.uuid4().hex);runroot.mkdir(parents=True)
    root_label=runroot.relative_to(root).as_posix() if runroot.is_relative_to(root) else str(runroot)
    catalog=SyntheticCatalog(root/'tests/fixtures/ocr');auth=ControlledAuthorizer();store=BlobStore(runroot,auth,catalog);jobs=JobStore(runroot,auth)
    bundle=load_registry_json((root/'config/ocr.candidates.json').read_bytes()).bundle
    prefix='paddle-' if paddle else 'tess-'
    bundle=bundle.model_copy(update={'artifacts':tuple(a.model_copy(update={'rights_status':'DEVELOPMENT_ONLY'}) if a.artifact_id.root.startswith(prefix) else a for a in bundle.artifacts)})
    # Scope-bound development registry only; original registry/production status untouched.
    installroot=runroot/'installations'/installation_id;(installroot/'tessdata').mkdir(parents=True)
    assets=[]
    for name,artifact,source in [('eng.traineddata','tess-eng',root/'cache/m2-acquisition/tessdata/eng.traineddata'),
        ('vie.traineddata','tess-vie',root/'cache/m2-acquisition/tessdata/vie.traineddata'),
        ('composite.json','tess-combined',art/'TESSDATA_COMPOSITE_MANIFEST.json')]:
        dest=installroot/'tessdata'/name;shutil.copyfile(source,dest)
        assets.append(OcrInstalledFile(relative_path='tessdata/'+name,artifact_id=artifact,sha256=digest(dest.read_bytes()),byte_length=dest.stat().st_size))
    if paddle:
        assets=[]
        for folder,artifact in [('detector','paddle-det'),('recognizer','paddle-latin-rec')]:
            for filename in ('inference.json','inference.pdiparams','inference.yml','config.json'):
                dest=installroot/folder/filename;dest.parent.mkdir(exist_ok=True);shutil.copyfile(root/'cache/m2-acquisition'/folder/filename,dest)
                aid=artifact if filename=='inference.pdiparams' else 'paddle-latin-dictionary' if folder=='recognizer' and filename=='inference.yml' else None
                assets.append(OcrInstalledFile(relative_path=folder+'/'+filename,artifact_id=aid,sha256=digest(dest.read_bytes()),byte_length=dest.stat().st_size))
    subset=json.loads((art/'TESSERACT_SUBSET.json').read_bytes())
    if paddle:
        # Installation binds loader-critical runtime versions, while the full
        # 65-package lock/hash receipt remains the separate installation gate.
        critical={'paddleocr','paddlepaddle','paddlex','numpy','opencv-contrib-python','pillow','pydantic','pydantic-core','pypdfium2','typing-extensions'}
        subset={'packages':[p for p in json.loads((art/'dependencies/CLOSURE.json').read_bytes())['packages'] if p['name'] in critical]}
    version=json.loads((art/'TESSERACT_RUNTIME_PROBE.json').read_bytes())['version']['runtime'].splitlines()[0]
    if paddle:version=json.loads((art/'PADDLE_RUNTIME_OWNED_PROFILE.json').read_bytes())['result']['paddle']
    install=OcrInstallation(installation_id=installation_id,registry_sha256=bundle_digest(bundle),engine_id=engine_id,adapter='paddle_mobile' if paddle else 'tesseract',
        packages={p['name']:p['version'] for p in subset['packages']},files=tuple(assets),runtime_version=version,tesseract_psm=args.psm)
    encoded=install.model_dump_json().encode();(installroot/'installation.json').write_bytes(encoded)
    receipt={'scope':'controlled_synthetic_qualification','owner_approval_ref':'COMPLETION_AUTHORITY+explicit-native-terms-reply',
        'installation_sha256':digest(encoded),'registry_sha256':bundle_digest(bundle),'source_catalog_sha256':digest((catalog.root/'manifest.json').read_bytes()),
        'expires_monotonic_ms':int(time.monotonic()*1000)+600000}
    (installroot/'controlled-permit.json').write_text(json.dumps(receipt),encoding='utf8')
    budget=ResourceBudget(ram_bytes=384000000,vram_bytes=0,temp_bytes=16000000,cache_bytes=0,cpu_slots=1,max_threads=1,max_inflight_pixels=8000000,max_batch_items=32,max_attempts=2)
    resource=json.loads((art/'CAPABILITY_RESOURCE_AUTHORITY.json').read_bytes()) if (art/'CAPABILITY_RESOURCE_AUTHORITY.json').exists() else None
    aggregate=resource['aggregate_ram_bytes'] if resource else budget.ram_bytes
    reserve=resource['coordinator_reserve_bytes'] if resource else 0
    service=NativeService(store,jobs,NativeWorker(runroot/'native-workers',catalog));manager=LocalOcrResources(runroot/'ledger',budget.model_copy(update={'ram_bytes':aggregate}),coordinator_ram_reserve=reserve)
    worker=OcrWorker(runroot/'ocr-workers',catalog,bundle,runroot/'installations',interpreter=worker_python,aggregate_ram_bytes=aggregate)
    coordinator=OcrCoordinator(service,bundle,manager,worker);records=[]
    # Literal expected fixture file remains immutable. Clipped/noise outcomes are reported, never coerced.
    from_expected=json.loads((catalog.root/'expected.json').read_bytes())
    cases=from_expected if isinstance(from_expected,list) else from_expected['cases']
    for index,case in enumerate(cases):
        if args.only and case['id']!=args.only:continue
        name=case.get('id',case.get('name'));ctx=ExecutionContext(tenant_id='synthetic',principal_id='qualifier',request_id='req-'+uuid.uuid4().hex,
            semantic_policy='controlled-synthetic-qualification',authorizer_ref='local-current-grants',source_tier='public',deadline=Deadline(clock_id='host-monotonic',monotonic_ms=int(time.monotonic()*1000)+(60000 if paddle else 30000)))
        auth.grant(ctx,'ingest','create');source=Ingestor(catalog.root,store).ingest(name+'.pdf',ctx).source
        for op in ('read','process'):auth.grant(ctx,source.source_id.root,op)
        attempt=AttemptRef(task_id='native-'+uuid.uuid4().hex,attempt_id='attempt-'+uuid.uuid4().hex,epoch=1,lease_id='lease-'+uuid.uuid4().hex,owner_id='qualifier',source_revision=source.revision_id)
        parent,result,_=service.process(WorkerRequest(source=source,execution=ctx,attempt=attempt,budget=budget,limits=NativeLimits()),'qual-'+str(index))
        handoff=result.ocr_requirements[0]
        for variant in (('raw','clean') if args.variant=='both' else (args.variant,)):
            item=OcrItem(item_id=handoff.item_id,region=handoff.region,printed_code=None,role=case['role'],locale=LocaleProfile(locale=case['locale']))
            items=(item,)
            if name=='batch':
                cells=json.loads((art/'BATCH_FIXTURE_ORACLE.json').read_bytes())['cells'];items=tuple(item.model_copy(update={'item_id':c['id'],'region':handoff.region.model_copy(update={'region_id':c['id'],'bbox':Box(x0=float(c['bbox'][0]),y0=float(c['bbox'][1]),x1=float(c['bbox'][2]),y1=float(c['bbox'][3]))})}) for c in cells)
            d,inputs=coordinator.prepare(parent.job_id,handoff,ctx,engine_id,installation_id=installation_id,variant=variant,items=items,languages=('eng',) if paddle else ('vie','eng'))
            try:job,response,evidence=coordinator.execute(d,inputs)
            except Exception as error:
                failures=[json.loads(p.read_bytes()) for p in runroot.glob('ocr-failures/*/*.json')]
                (art/'CAPABILITY_EXECUTION_FAILURE.json').write_text(json.dumps({'error':str(error),'root':root_label,'failures':failures},indent=2)+'\n',encoding='utf8');raise
            records.append({'fixture':name,'variant':variant,'oracle':case,'state':job.state,'response':response.model_dump(mode='json'),'worker':evidence})
            (runroot/'qualification-progress.json').write_text(json.dumps({'records':records,'status':'RUNNING_NOT_FINAL'}),encoding='utf8')
    source_hashes={p.relative_to(root/'src').as_posix():digest(p.read_bytes()) for p in (root/'src/finagent').rglob('*.py')}
    installed=worker_site
    worker_hashes={name:digest((installed/name).read_bytes()) for name in source_hashes}
    report={'executed_at_utc':datetime.now(timezone.utc).isoformat(),'command':[sys.executable,*sys.argv],'source_hashes':source_hashes,'worker_source_hashes':worker_hashes,'worker_source_matches':worker_hashes==source_hashes,'runtime':version,'engine':engine_id,'scope':'actual synthetic '+args.engine+' adapter inference only','registry_production_qualified':False,
        'installation':install.model_dump(mode='json'),'receipt':receipt,'records':records,'root':root_label,'real_input':'BLOCKED','financial_admission':False}
    # Preserve the owner-reviewed historical twenty-call Tesseract baseline.
    target='TESSERACT_CAPABILITY_QUALIFICATION.json'
    if paddle:target='PADDLE_NUMERIC_QUALIFICATION.json'
    if args.only:target='CAPABILITY_'+args.engine.upper()+'_'+args.only+'_'+args.variant+'_PSM'+str(args.psm)+'.json'
    with (art/'CAPABILITY_EXECUTION_HISTORY.jsonl').open('a',encoding='utf8') as history:history.write(json.dumps(report)+'\n')
    (art/target).write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'actual_runs':len(records),'inference_count':sum(r['response']['inference_executed'] for r in records),'errors':[r['response']['error_code'] for r in records if r['response']['error_code']]}))
    return 0 if records and all(r['response']['status']=='OK' and r['response']['inference_executed'] for r in records) else 1


if __name__=='__main__':raise SystemExit(main())
