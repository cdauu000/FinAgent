"""Compare two lexical rankers on source-bound public DEV note observations."""
import json
from pathlib import Path

from check_b01_checkpoint import replay
from evidence_runs import new_run, save
from finagent.contracts.identity import SourceRef
from finagent.evidence_retrieval import bm25
from finagent.local_store import digest, read_bounded
from finagent.table_structure import folded, line_region


PROFILE = "20261206T082848Z-9fbb50626a0b47dc90e1f436e6abdc93"
PIN = "5e7fc1de38bd16f5ec2375787f7d65d00422610c03c7fa55d9fb5529c108d930"
CASES = (
    ("nguyên tắc giá gốc ngoại trừ",18,"NGUYEN TAC GIA GOC NGOAI TRU"),
    ("hop nhat kinh doanh",18,"HOP NHAT KINH DOANH"),
    ("đơn vị tiền tệ trong kế toán",19,"DON VI TIEN TE TRONG KE TOAN"),
    ("dong viet nam",19,"DONG VIET NAM"),
    ("vì sao dòng tiền thay đổi giữa hai kỳ",None,None),
)


def main():
    root=Path(__file__).resolve().parents[1]
    path=root/"artifacts/m7/runs"/PROFILE/"PUBLIC_OCR_PROFILE.json"
    raw=read_bounded(path,500_000,expected_root=path.parent)
    if digest(raw)!=PIN:
        raise ValueError("Unexpected public DEV inspection profile")
    profile=json.loads(raw)
    source=SourceRef.model_validate_json(json.dumps(profile["source"]))
    packet=Path(profile["local_checkpoint_packet"])
    docs=[]
    for page in (profile,*profile["related_pages"]):
        item,(lines,_,_)=replay(page,packet,source)
        for n,line in enumerate(lines):
            text=" ".join(word for word,*_ in line)
            region=line_region(item.region,[ref for _,ref,*_ in line],f"dev-note-{page['page']}-{n}")
            docs.append(dict(id=region.region_id.root,snapshot=PIN,page=page["page"],lexical=text,
                             region=region.model_dump(mode="json"),text_sha256=digest(text.encode())))
    results={}
    for name,normal in (("bm25",lambda value:value),("bm25_folded",folded)):
        corpus=[doc|{"lexical":normal(doc["lexical"]),"original":doc["lexical"]} for doc in docs]
        rows=[]
        for query,page,anchor in CASES:
            ranks=bm25(corpus,normal(query))[:3]
            rank=next((i for i,row in enumerate(ranks,1)
                       if anchor and row["page"]==page and anchor in folded(row["original"])),None)
            rows.append(dict(query=query,expected_page=page,expected_anchor=anchor,relevant_rank=rank,
                results=[{key:row[key] for key in ("id","page","region","text_sha256")} for row in ranks]))
        results[name]=dict(top1=sum(r["relevant_rank"]==1 for r in rows),
                           top3=sum(r["relevant_rank"] is not None for r in rows),cases=rows)
    run=new_run(root,"m7")
    save(run,"FPT_NARRATIVE_RETRIEVAL.json",dict(source=profile["source"],source_profile_sha256=PIN,
        scope="development-inspection-only",financial_admission=False,identity="verified-original-checkpoint",
        pages=sorted({doc["page"] for doc in docs}),documents=len(docs),results=results))
    print(run.relative_to(root))
    print({name:(row["top1"],row["top3"]) for name,row in results.items()})


if __name__=="__main__":
    main()
