"""Context metadata is synthetic; source positions identify cells, not printed codes."""
from datetime import date

import pytest
from pydantic import ValidationError

from finagent.contracts.base import ContractError
from finagent.contracts.identity import SourceRef, PageRef
from finagent.contracts.geometry import Box, CoordinateSpace, RegionRef
from finagent.contracts.numeric import DecimalValue
from finagent.contracts.context import (
    StockPeriod, FlowPeriod, SourcePrecision, EvidenceRef, BindingEvidence,
    ContextBinding, require_same_context,
)

def region(name="region1"):
    source=SourceRef(tenant_id="tenant1",document_id="doc1",source_id="source1",
        revision_id="revision1",sha256="a"*64,byte_length=42)
    page=PageRef(source=source,page_id="page1",physical_index=0,physical_number=1,printed_label="iv")
    return RegionRef(region_id=name,page=page,
        space=CoordinateSpace(space_id="page-space",unit="pdf_point",orientation="original",origin="top_left",
            bounds=Box(x0=0,y0=0,x1=200,y1=300)),bbox=Box(x0=10,y0=20,x1=50,y1=40))

def context_data():
    reg=region()
    evidences=tuple(BindingEvidence(field=field,level="row" if field=="period" else "subtable",
        evidence=EvidenceRef(evidence_id="e-"+field,region=reg,kind="synthetic"),
        asserted_value="synthetic-"+field,disposition="supports")
        for field in ("concept","period","scope","measure","currency","unit_multiplier",
                      "precision","basis","row_role","column_role"))
    return dict(source=reg.page.source,document_id="doc1",statement_id="statement1",table_id="table1",
        subtable_id="subtable1",header_path=("header1","header-current"),row_id="row1",column_id="column1",
        row_role="closing",column_role="value",concept="assets",
        period=StockPeriod(as_of=date(2026,3,31),fiscal_year=2026),scope="separate",measure="amount",
        currency="VND",unit_multiplier=DecimalValue(value="1",scale=0),
        precision=SourcePrecision(kind="exact",display_increment="0",evidence_refs=("e-precision",)),
        basis="book_value",state="RESOLVED",ambiguities=(),evidence=evidences)

def test_row_subtable_context_preserves_evidence_and_roundtrip():
    c=ContextBinding(**context_data())
    assert c.period.kind=="stock" and c.evidence[1].level=="row"
    assert c.header_path==("header1","header-current")
    assert ContextBinding.model_validate_json(c.model_dump_json())==c
    assert c.is_supported_measure

@pytest.mark.parametrize("change",[{"period":None},{"scope":None},{"unit_multiplier":None},{"evidence":()}])
def test_resolved_cannot_hide_missing_context(change):
    with pytest.raises(ValidationError):ContextBinding(**(context_data()|change))

def test_ambiguity_and_conflict_do_not_default_to_local_metadata():
    d=context_data()
    ambiguous=ContextBinding(**(d|{"state":"AMBIGUOUS","scope":None,"ambiguities":("scope",)}))
    with pytest.raises(ContractError,match="UNRESOLVED_CONTEXT"):
        require_same_context(ambiguous,ContextBinding(**d))
    opposite=d["evidence"][2].validated_copy(asserted_value="consolidated",disposition="opposes",level="document")
    conflict=ContextBinding(**(d|{"state":"CONFLICTING","ambiguities":("scope",),"evidence":d["evidence"]+(opposite,)}))
    assert conflict.state=="CONFLICTING"
    with pytest.raises(ValidationError):conflict.validated_copy(state="RESOLVED",ambiguities=())

def test_stock_flow_dates_and_units_are_not_interchangeable():
    c=ContextBinding(**context_data())
    flow=FlowPeriod(start=date(2026,1,1),end=date(2026,3,31),period_type="quarter",
                    fiscal_year=2026,quarter=1)
    other=c.validated_copy(period=flow)
    for mismatch in (other,c.validated_copy(unit_multiplier=DecimalValue(value="1000000",scale=0)),
                     c.validated_copy(scope="consolidated")):
        with pytest.raises(ContractError,match="CONTEXT_MISMATCH"):
            require_same_context(c,mismatch)
    with pytest.raises(ValidationError):
        StockPeriod(as_of=date(2026,3,31),fiscal_year=2026,start=date(2026,1,1))
    with pytest.raises(ValidationError):
        FlowPeriod(start=date(2026,4,1),end=date(2026,3,31),period_type="quarter",fiscal_year=2026,quarter=1)

def test_unsupported_measure_is_preserved_not_money_coerced():
    d=context_data()
    c=ContextBinding(**(d|{"measure":"per_share"}))
    assert c.measure=="per_share" and not c.is_supported_measure
    with pytest.raises(ValidationError):
        ContextBinding(**(d|{"measure":"count","currency":"VND"}))
    with pytest.raises(ValidationError):
        ContextBinding(**(d|{"document_id":"other-document"}))

def test_source_precision_needs_evidence():
    with pytest.raises(ValidationError):
        SourcePrecision(kind="rounded",display_increment="0.1",evidence_refs=())
    assert SourcePrecision(kind="rounded",display_increment="1000000",evidence_refs=("proof",)).display_increment=="1000000"
