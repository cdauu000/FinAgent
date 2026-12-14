"""Select facts from current-authorized, immutable snapshots, with explicit availability."""
import json

from .contracts.analytics import AsReportedSnapshotManifest, MultiPeriodSnapshotManifest, PublicDevSnapshotManifest
from .contracts.publication import PublicDevSnapshotRef
from .contracts.base import ContractError
from .contracts.numeric import parse_decimal
from .statements import fingerprint, POLICY, TEMPLATE


def manifest_hash(manifest):
    return fingerprint(manifest.model_dump(mode="json",exclude={"sha256"}))


def eligible_availability(availability, cutoff, selection, knowledge_basis):
    if len(availability)>16 or len({a.snapshot.sha256 for a in availability})!=len(availability):
        raise ContractError("INVALID_AVAILABILITY_SET")
    if selection not in ("explicit-original","explicit-revision","restatement-known-at-cutoff") or knowledge_basis not in ("publication","ingestion"):
        raise ContractError("INVALID_SELECTION_POLICY")
    if knowledge_basis=="ingestion" and selection=="restatement-known-at-cutoff":
        raise ContractError("RESTATEMENT_REQUIRES_PUBLICATION_EVIDENCE")
    visible=[a for a in availability if a.effective<=cutoff and a.ingested<=cutoff
             and (a.published is None and knowledge_basis=="ingestion"
                  or a.published is not None and a.published<=cutoff)]
    if selection=="explicit-original":
        if any(a.snapshot.revision!=1 or a.replaces for a in visible):
            raise ContractError("ORIGINAL_SELECTION_REQUIRES_ORIGINAL")
    if selection!="restatement-known-at-cutoff":
        return visible
    by_pin={a.snapshot.sha256:a for a in visible}
    replacements=set()
    for a in visible:
        if a.replaces is None:
            continue
        previous=by_pin.get(a.replaces)
        if (previous is None or a.snapshot.source.tenant_id!=previous.snapshot.source.tenant_id
                or a.effective!=previous.effective or a.published<=previous.published
                or (a.snapshot.source==previous.snapshot.source and a.snapshot.revision<=previous.snapshot.revision)):
            raise ContractError("INVALID_RESTATEMENT_RELATION")
        replacements.add(a.replaces)
    return [a for a in visible if a.snapshot.sha256 not in replacements]


def pin_manifest(store, ctx, requirements, availability, *, entity, scope, cutoff,
                 selection, knowledge_basis, profile, definitions_sha256):
    """Availability is supplied by the configured synthetic evidence catalog."""
    selected=eligible_availability(availability,cutoff,selection,knowledge_basis)
    profile_hash=fingerprint(profile.model_dump(mode="json"))
    reported=getattr(store,"as_reported",None)
    joint=getattr(store,"joint_reported",None)
    releases=[]
    for record in selected:
        body,regions=store.analytics_snapshot(ctx,record.snapshot)
        approval=reported or (store.reported_approval(record.snapshot) if joint else None)
        policy,template=(approval.output_policy,approval.template) if approval else (POLICY,TEMPLATE)
        if (body["numeric_profile_sha256"]!=profile_hash or body["policy"]!=policy or body["template"]!=template):
            raise ContractError("ANALYTICS_SNAPSHOT_POLICY")
        releases.append((record.snapshot,body,regions))
    templates={(body["template_sha256"],body["rules_sha256"]) for _,body,_ in releases}
    if len(templates)>1:
        raise ContractError("INCOMPATIBLE_TEMPLATE_REVISIONS")
    template,rules=next(iter(templates),(None,None))
    if not 1<=len(requirements)<=128 or len({(r.concept,r.period) for r in requirements})!=len(requirements):
        raise ContractError("DUPLICATE_REQUIREMENT")
    requirements=sorted(requirements,key=lambda r:(r.concept,json.dumps(r.period.model_dump(mode="json"),sort_keys=True)))
    facts,unresolved=[],[]
    for requirement in requirements:
        period=requirement.period.model_dump(mode="json")
        matches=[]
        blocked=False
        for ref,body,regions in releases:
            blocked |= any(r==dict(concept=requirement.concept,entity=entity,scope=scope,period=period)
                           for r in body.get("blocked_contexts",()))
            for row in body["facts"]:
                binding=row["context"]
                if (row["concept"]!=requirement.concept or row["entity"]!=entity or binding["period"]!=period
                        or binding["scope"]!=scope):
                    continue
                known=(binding["state"]=="RESOLVED" or (reported or joint) and row.get("reporting")==body["reporting"]
                    and binding["state"]=="AMBIGUOUS" and binding["ambiguities"]==["precision"])
                if (row["grade"] not in ("A","B") or not known or binding["measure"]!="amount"
                        or binding["source"]!=ref.source.model_dump(mode="json")):
                    blocked=True
                    continue
                value=parse_decimal(row["value"],profile)
                matches.append(dict(snapshot=ref.model_dump(mode="json"),fact_id=row["candidate_id"],concept=row["concept"],
                    statement=row["statement"],entity=entity,scope=scope,period=period,currency=binding["currency"],
                    multiplier=binding["unit_multiplier"],basis=binding["basis"],role=binding["row_role"],
                    precision=binding["precision"],value=value.model_dump(mode="json"),grade=row["grade"],
                    region=regions[row["candidate_id"]],support=row["support_sha256"]) |
                    ({"reporting":row["reporting"]} if reported or joint else {}))
        if len(matches)==1 and not blocked:
            facts.append(matches[0])
        else:
            unresolved.append([requirement.model_dump(mode="json"),
                               "CONFLICT" if len(matches)>1 else "BLOCKED" if blocked else "MISSING"])
    canonical=dict(tenant=ctx.tenant_id.root,entity=entity,scope=scope,cutoff=cutoff.isoformat(),selection=selection,
        selection_version="1.0.0",knowledge_basis=knowledge_basis,requirements=[r.model_dump(mode="json") for r in requirements],
        selected=[a.model_dump(mode="json") for a in sorted(selected,key=lambda a:a.snapshot.sha256)],facts=facts,
        unresolved=unresolved,template_sha256=template,rules_sha256=rules,profile_sha256=profile_hash,
        definitions_sha256=definitions_sha256)
    # JSON-bound geometry normalizes coordinates to floats before the pin is computed.
    if reported or joint:
        canonical["reporting"]=(reported.cells[0].reporting if reported else joint.reporting).model_dump(mode="json")
        manifest_type=AsReportedSnapshotManifest
    elif any(isinstance(record.snapshot,PublicDevSnapshotRef) for record in selected):
        if not all(isinstance(record.snapshot,PublicDevSnapshotRef) for record in selected):
            raise ContractError("ANALYTICS_SNAPSHOT_POLICY")
        manifest_type=PublicDevSnapshotManifest
    else:
        manifest_type=MultiPeriodSnapshotManifest
    manifest=manifest_type.model_validate_json(json.dumps(dict(canonical,sha256="0"*64)))
    manifest=manifest.model_copy(update={"sha256":manifest_hash(manifest)})
    for record in manifest.selected:
        store.read(ctx,record.snapshot)
    return manifest
