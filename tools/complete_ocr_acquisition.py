"""Manual exact delegated wheel acquisition and official dictionary investigation.

No installation, import of OCR SDKs or model loading. Unclear-license wheel is
held, not guessed; existing old model bytes are never changed.
"""
import hashlib
import json
from pathlib import Path
import urllib.request
import unicodedata
import zipfile


def main():
    root=Path(__file__).resolve().parents[1];art=root/'artifacts/ocr';cache=root/'cache/m2-acquisition/wheels'
    baseline=json.loads((art/'COMPLETION_AUTHORITY.json').read_bytes())
    proposal=art/'dependencies/TRANSITIVE_ACQUISITION_PROPOSAL.json'
    if hashlib.sha256(proposal.read_bytes()).hexdigest()!=baseline['transitive_proposal_sha256']:raise ValueError('PROPOSAL_IDENTITY_MISMATCH')
    rows=json.loads(proposal.read_bytes())['packages'];report={'scope':'conditional M2 completion, acquisition only','files':[],'held':[],'failures':[],'installed':False,'executed':False}
    target=art/'COMPLETION_ACQUISITION.json'
    def save():target.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    for r in rows:
        if r['name']=='python-bidi' and not (art/'PYTHON_BIDI_LICENSE_REVIEW.json').is_file():
            report['held'].append({'name':r['name'],'reason':'LGPL classifier does not specify version/scope; license clarification before acquisition'});save();continue
        if not r['url'].startswith('https://files.pythonhosted.org/packages/') or not r['filename'].endswith('.whl'):raise ValueError('OFFICIAL_SOURCE_REQUIRED')
        path=cache/r['filename']
        try:
            if not path.exists():
                # Exact versions/URLs/expected hashes recorded in proposal before acquisition.
                with urllib.request.urlopen(r['url'],timeout=25) as response:
                    if not response.geturl().startswith('https://files.pythonhosted.org/packages/'):raise ValueError('SOURCE_REDIRECT_DENIED')
                    data=response.read(r['bytes']+1)
                if len(data)!=r['bytes'] or hashlib.sha256(data).hexdigest()!=r['sha256']:raise ValueError('HASH_OR_SIZE_MISMATCH_STOPPED')
                path.write_bytes(data)
            if path.stat().st_size!=r['bytes'] or hashlib.sha256(path.read_bytes()).hexdigest()!=r['sha256']:raise ValueError('EXISTING_HASH_MISMATCH_STOPPED')
            licenses=[]
            with zipfile.ZipFile(path) as archive:
                for entry in archive.infolist():
                    if not entry.is_dir() and entry.file_size<2_000_000 and any(k in entry.filename.lower() for k in ('license','copying','notice')):
                        content=archive.read(entry);licenses.append({'member':entry.filename,'sha256':hashlib.sha256(content).hexdigest(),'text':content.decode('utf8',errors='replace')})
            report['files'].append({'name':r['name'],'version':r['version'],'path':path.relative_to(root).as_posix(),'sha256':r['sha256'],'bytes':r['bytes'],'licenses':licenses})
        except Exception as error:report['failures'].append({'name':r['name'],'error':type(error).__name__+': '+str(error)})
        save()
    # Metadata/source-only investigation: pinned source commit, no replacement weights.
    investigation={'candidates':[],'replacement_weights_acquired':False,'training_or_dictionary_modification':False}
    try:
        with urllib.request.urlopen('https://api.github.com/repos/PaddlePaddle/PaddleOCR/commits/main',timeout=20) as response:head=json.load(response)['sha']
        # Independent authored Unicode repertoire, including NFC and NFD probes.
        bases='a\u0103\u00e2e\u00eai o\u00f4\u01a1u\u01b0y'.replace(' ','')
        tones=['','\u0300','\u0301','\u0303','\u0309','\u0323'];required=set('0123456789-(),.%/\u0111\u0110')
        for base in bases:
            for case in (base,base.upper()):
                for tone in tones:required.update(unicodedata.normalize('NFC',case+tone))
        for name in ('latin_dict.txt','ppocrv5_latin_dict.txt','ppocrv6_tiny_dict.txt','vi_dict.txt'):
            url='https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/'+head+'/ppocr/utils/dict/'+name
            try:
                with urllib.request.urlopen(url,timeout=20) as response:data=response.read(1_000_000)
                entries=set(data.decode('utf8').splitlines());missing=sorted(required-entries)
                investigation['candidates'].append({'source':url,'commit':head,'dictionary_sha256':hashlib.sha256(data).hexdigest(),'entries':len(entries),'missing_required_nfc':[hex(ord(c)) for c in missing],
                    'nfd_combining_coverage':all(c in entries for c in '\u0300\u0301\u0303\u0309\u0323'),'full_weights_decoder_pair_verified':False,'status':'STATIC_REPERTOIRE_FAILED' if missing else 'MODEL_PAIR_NOT_VERIFIED'})
            except Exception as error:investigation['candidates'].append({'source':url,'status':'NOT_INSPECTED','error':str(error)})
        investigation['selection']='BLOCKED: no inspected exact mobile weights/dictionary pair satisfies all gates; no model substitution'
    except Exception as error:investigation['research_error']=str(error)
    (art/'RECOGNIZER_INVESTIGATION.json').write_text(json.dumps(investigation,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'verified_wheels':len(report['files']),'held':report['held'],'failures':report['failures'],'candidate_static_checks':len(investigation['candidates'])}))
    return 0 if not report['failures'] else 1


if __name__=='__main__':raise SystemExit(main())
