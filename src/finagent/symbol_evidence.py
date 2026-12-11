"""Rebuild a grouped-integer proof from a broker-owned OCR checkpoint."""
import json
from typing import Literal

from pydantic import Field

from .contracts.base import ContractError, FrozenModel, IdText, Sha256
from .contracts.geometry import RasterProvenance, RegionRef
from .contracts.native import LocaleProfile, NormalizedToken
from .contracts.ocr import OcrAdmissionDispatch, OcrInspectionDispatch, OcrWorkerResponse, ReadingAncestry
from .evidence_cells import reconstruct_grouped_symbols
from .local_store import digest, strict_json
from .native_numbers import normalize
from .ocr_adapters import decode_input
from .registry import bundle_digest


class SymbolGlyph(FrozenModel):
    text: str = Field(min_length=1, max_length=1)
    box: tuple[int, int, int, int]
    baseline: tuple[tuple[int, int], tuple[int, int]]
    line: int = Field(ge=1)
    word: int = Field(ge=1)
    ink_pixels: int = Field(ge=1)


class SymbolProof(FrozenModel):
    algorithm: Literal["tesseract-grouped-integer-1"] = "tesseract-grouped-integer-1"
    dispatch_sha256: Sha256
    response_sha256: Sha256
    symbols_sha256: Sha256
    registry_sha256: Sha256
    cell: RegionRef
    raster: RasterProvenance
    item_id: IdText
    reading_id: IdText
    recognizer: ReadingAncestry
    original_literal: str = Field(max_length=128)
    symbols: tuple[SymbolGlyph, ...] = Field(min_length=3, max_length=128)
    join_gaps: tuple[int, ...] = Field(min_length=1, max_length=7)
    reconstructed_literal: str = Field(max_length=128)
    numeric_profile: IdText
    normalized: NormalizedToken


def require_committed_symbols(dispatch, response, packet):
    """Check the sidecar against the sealed response before storing or replaying it."""
    if (not isinstance(dispatch,OcrAdmissionDispatch) or dispatch.symbol_item is None
            or response.status!="OK" or response.result is None or not isinstance(packet,dict)
            or set(packet)!={"readings","dispatch_sha256","response_sha256"}
            or packet["dispatch_sha256"]!=response.dispatch_sha256
            or packet["response_sha256"]!=digest(response.model_dump_json().encode())):
        raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")
    key=dispatch.symbol_item.root
    reading=next((row for row in response.result.observations if row.item_id.root==key),None)
    entries=packet["readings"]
    if (reading is None or reading.status!="READ" or not isinstance(entries,dict) or set(entries)!={key}
            or not isinstance(entries[key],dict) or set(entries[key])!={"reading_id","input_sha256","symbols"}
            or (entries[key]["reading_id"],entries[key]["input_sha256"])!=(reading.reading_id.root,reading.input_sha256)
            or not isinstance(entries[key]["symbols"],list) or not 3<=len(entries[key]["symbols"])<=128):
        raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")


def checkpoint_reading(originals, pins, *, item_id, cell, crop_sha256, registry, engine, committed=False):
    """The caller supplies independently pinned bytes from the trusted checkpoint reader."""
    for name,limit in (("dispatch",128_000),("response",1_000_000)):
        if (name not in originals or name not in pins or len(originals[name])>limit
                or digest(originals[name])!=pins[name]):
            raise ContractError("SYMBOL_CHECKPOINT_PIN")
        strict_json(originals[name],limit)
    kind=OcrAdmissionDispatch if committed else OcrInspectionDispatch
    payload=kind.model_validate_json(originals["dispatch"])
    response=OcrWorkerResponse.model_validate_json(originals["response"])
    task=payload.task
    if (task.engine_id.root!=engine or task.kind!="cell" or task.source!=cell.page.source
            or payload.registry_sha256!=bundle_digest(registry) or response.result is None
            or response.dispatch_sha256!=pins["dispatch"] or response.attempt!=task.attempt):
        raise ContractError("SYMBOL_CHECKPOINT_SCOPE")
    registry.validate_observation_refs(task,response.result)
    item=next((item for item in task.items if item.item_id.root==item_id),None)
    reading=next((o for o in response.result.observations if o.item_id.root==item_id),None)
    if (item is None or item.input_raster is None or item.input_variant!="raw" or reading is None
            or reading.status!="READ" or not reading.raw_text or reading.ancestry.cache_parent_reading_id is not None
            or item.region.page!=cell.page or item.region.space!=cell.space
            or item.input_raster.sha256!=crop_sha256 or not (
                item.input_raster.source_coverage.contains(cell.bbox)
                or cell.bbox.contains(item.input_raster.source_coverage))):
        raise ContractError("SYMBOL_CELL_SCOPE")
    if committed and (item.region!=cell or item.printed_code!="20" or item.role!="amount"
            or item.locale!=LocaleProfile(locale="vi-VN") or not item.input_raster.source_coverage.contains(cell.bbox)
            or (payload.symbol_item.root if payload.symbol_item else None)!=(item_id if engine=="tesseract-vie-eng" else None)):
        raise ContractError("SYMBOL_CELL_SCOPE")
    artifact=next(a for a in registry.artifacts if a.artifact_id==reading.ancestry.artifact_id)
    if artifact.rights_status not in ("DEVELOPMENT_ONLY","REVIEWED_SCOPE") or artifact.ancestry_state!="known":
        raise ContractError("SYMBOL_RECOGNIZER_SCOPE")
    return item,reading


def rebuild_symbol_proof(originals,pins,*,item_id,cell,crop_sha256,registry,profile,committed=False):
    """Validate the original packet and pixel ink, then normalize the recovered literal."""
    item,reading=checkpoint_reading(originals,pins,item_id=item_id,cell=cell,crop_sha256=crop_sha256,
                                   registry=registry,engine="tesseract-vie-eng",committed=committed)
    raster=item.input_raster
    if (not raster.parent_raster_hash or raster.kind!="composed_page_raster"
            or raster.composition_status!="recorded" or raster.clip_reason!="REQUESTED_REGION_PIXEL_OUTWARD_ROUNDING"):
        raise ContractError("SYMBOL_RASTER_PROVENANCE")
    if ("symbols" not in originals or "symbols" not in pins or digest(originals["symbols"])!=pins["symbols"]
            or "crop" not in originals or len(originals["crop"])>1_000_000):
        raise ContractError("SYMBOL_CHECKPOINT_PIN")
    packet=strict_json(originals["symbols"],128_000)
    if committed:
        require_committed_symbols(OcrAdmissionDispatch.model_validate_json(originals["dispatch"]),
                                  OcrWorkerResponse.model_validate_json(originals["response"]),packet)
    elif (not isinstance(packet,dict) or set(packet)!={"dispatch_sha256","readings"}
            or packet["dispatch_sha256"]!=pins["dispatch"]
            or not isinstance(packet["readings"],dict) or item_id not in packet["readings"]):
        raise ContractError("SYMBOL_CHECKPOINT_SCOPE")
    entry=packet["readings"][item_id]
    if (not isinstance(entry,dict) or set(entry)!={"reading_id","input_sha256","symbols"}
            or (entry["reading_id"],entry["input_sha256"])!=(reading.reading_id.root,crop_sha256)
            or not isinstance(entry["symbols"],list) or not 3<=len(entry["symbols"])<=128):
        raise ContractError("SYMBOL_READING_SCOPE")
    glyphs=tuple(SymbolGlyph.model_validate_json(json.dumps(g)) for g in entry["symbols"])
    owned=cell if raster.source_coverage.contains(cell.bbox) else cell.model_copy(update={"bbox":raster.source_coverage})
    literal=reconstruct_grouped_symbols(reading.model_copy(update={"region":owned}),raster,
                                        [g.model_dump() for g in glyphs])
    if literal is None:
        raise ContractError("SYMBOL_RECONSTRUCTION_UNRESOLVED")
    with decode_input(originals["crop"],item,262_144) as image, image.convert("L") as luminance:
        for glyph in glyphs:
            with luminance.crop(glyph.box) as pixels:
                if glyph.ink_pixels!=sum(pixels.histogram()[:128]):
                    raise ContractError("SYMBOL_INK_MISMATCH")
    normalized=normalize(literal,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
    if normalized.status!="NUMERIC":
        raise ContractError("SYMBOL_NORMALIZATION_UNRESOLVED")
    offset=0
    gaps=[]
    for part in reading.raw_text.split()[:-1]:
        offset+=len(part)
        gaps.append(glyphs[offset].box[0]-glyphs[offset-1].box[2])
    return SymbolProof(dispatch_sha256=pins["dispatch"],response_sha256=pins["response"],symbols_sha256=pins["symbols"],
                       registry_sha256=bundle_digest(registry),numeric_profile=profile.profile_id,
                       cell=cell,raster=raster,item_id=item_id,reading_id=reading.reading_id.root,
                       recognizer=reading.ancestry,original_literal=reading.raw_text,symbols=glyphs,
                       join_gaps=tuple(gaps),reconstructed_literal=literal,normalized=normalized)
