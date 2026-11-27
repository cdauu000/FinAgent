"""Finite synthetic-tested geometry, with no PDF/image renderer or source mutation."""
from __future__ import annotations

import math
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .base import ContractError, FiniteCoordinate, FrozenModel, IdText, PositiveInt, Sha256
from .identity import PageRef, RegionId

PositiveFinite = Annotated[float, Field(strict=True, gt=0, le=1e9, allow_inf_nan=False)]
RasterDimension = Annotated[int, Field(strict=True, ge=1, le=1_000_000)]


class Box(FrozenModel):
    x0: FiniteCoordinate
    y0: FiniteCoordinate
    x1: FiniteCoordinate
    y1: FiniteCoordinate

    @model_validator(mode="after")
    def area(self) -> Self:
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError("Box must have positive finite area")
        return self

    @property
    def width(self) -> float:
        return self.x1-self.x0

    @property
    def height(self) -> float:
        return self.y1-self.y0

    def contains(self, other: Box) -> bool:
        return self.x0 <= other.x0 < other.x1 <= self.x1 and self.y0 <= other.y0 < other.y1 <= self.y1


class Affine(FrozenModel):
    # x'=a*x+c*y+e; y'=b*x+d*y+f, in explicitly named coordinate spaces.
    a: FiniteCoordinate
    b: FiniteCoordinate
    c: FiniteCoordinate
    d: FiniteCoordinate
    e: FiniteCoordinate
    f: FiniteCoordinate

    @model_validator(mode="after")
    def invertible(self) -> Self:
        if self.a*self.d-self.b*self.c == 0:
            raise ValueError("Noninvertible affine transform")
        return self

    def apply(self, x: float, y: float) -> tuple[float, float]:
        if any(type(v) not in (int, float) or not math.isfinite(v) or abs(v)>1e9 for v in (x,y)):
            raise ContractError("INVALID_COORDINATE")
        result = (self.a*x+self.c*y+self.e, self.b*x+self.d*y+self.f)
        if any(not math.isfinite(v) or abs(v)>1e9 for v in result):
            raise ContractError("COORDINATE_OVERFLOW")
        return result

    def inverse(self) -> Affine:
        det = self.a*self.d-self.b*self.c
        return Affine(a=self.d/det,b=-self.b/det,c=-self.c/det,d=self.a/det,
                      e=(self.c*self.f-self.d*self.e)/det,
                      f=(self.b*self.e-self.a*self.f)/det)

    @classmethod
    def rotation(cls, degrees: int, *, width: float, height: float) -> Affine:
        if (type(degrees) is not int or degrees not in (0,90,180,270)
                or any(type(v) not in (float,int) or not math.isfinite(v)
                       or not 0<v<=1e9 for v in (width,height))):
            raise ContractError("INVALID_ROTATION")
        matrices = {
            0:(1,0,0,1,0,0),90:(0,1,-1,0,height,0),
            180:(-1,0,0,-1,width,height),270:(0,-1,1,0,0,width),
        }
        return cls(**dict(zip(("a","b","c","d","e","f"),matrices[degrees],strict=True)))


class CoordinateSpace(FrozenModel):
    space_id: IdText
    unit: Literal["pdf_point", "pixel"]
    orientation: Literal["original", "display", "raster"]
    origin: Literal["top_left", "bottom_left"]
    bounds: Box


class Point(FrozenModel):
    x: FiniteCoordinate
    y: FiniteCoordinate


class RegionRef(FrozenModel):
    region_id: RegionId
    page: PageRef
    space: CoordinateSpace
    bbox: Box

    @model_validator(mode="after")
    def within_space(self) -> Self:
        if not self.space.bounds.contains(self.bbox):
            raise ValueError("Region exceeds coordinate space bounds")
        return self


class PageGeometry(FrozenModel):
    page: PageRef
    media_box: Box
    crop_box: Box
    pdf_rotation: Literal[0,90,180,270]
    display_orientation: Literal["portrait", "landscape", "square"]

    @model_validator(mode="before")
    @classmethod
    def strict_rotation(cls, data: object) -> object:
        if isinstance(data,dict) and type(data.get("pdf_rotation")) is not int:
            raise ValueError("PDF rotation is an integer, never bool")
        return data

    @model_validator(mode="after")
    def page_boxes(self) -> Self:
        if not self.media_box.contains(self.crop_box):
            raise ValueError("CropBox must be within MediaBox")
        width,height = self.crop_box.width,self.crop_box.height
        if self.pdf_rotation in (90,270):
            width,height = height,width
        expected = "portrait" if height>width else "landscape" if width>height else "square"
        if self.display_orientation != expected:
            raise ValueError("Display orientation conflicts with actual rotated CropBox")
        return self


class RasterProvenance(FrozenModel):
    raster_id: IdText
    page: PageRef
    kind: Literal["composed_page_raster", "extracted_image_plane", "resampled_raster"]
    sha256: Sha256
    width: RasterDimension
    height: RasterDimension
    channels: Annotated[int, Field(strict=True, ge=1, le=4)]
    stride_bytes: PositiveInt
    render_dpi_x: PositiveFinite
    render_dpi_y: PositiveFinite
    embedded_dpi_x: PositiveFinite | None
    embedded_dpi_y: PositiveFinite | None
    placement_ppi_x: PositiveFinite | None
    placement_ppi_y: PositiveFinite | None
    source_space: IdText
    raster_space: IdText
    transform: Affine
    source_coverage: Box
    source_coverage_polygon: tuple[Point, ...] | None = Field(default=None,min_length=3,max_length=64)
    clipped: bool
    clip_reason: IdText | None = None
    clip_box: Box | None = None
    composition_status: Literal["recorded", "unknown"]
    composition_refs: tuple[IdText, ...] = Field(max_length=256)
    image_occurrences: tuple[IdText, ...] = Field(max_length=256)
    parent_raster_hash: Sha256 | None = None

    @model_validator(mode="after")
    def raster_contract(self) -> Self:
        if self.width*self.height>100_000_000 or self.stride_bytes<self.width*self.channels:
            raise ValueError("Raster dimensions/stride exceed draft transport envelope")
        if self.source_space == self.raster_space:
            raise ValueError("Source and raster spaces must have distinct IDs")
        if self.clipped != (self.clip_reason is not None and self.clip_box is not None):
            raise ValueError("Clipped raster requires actual clip box and reason")
        if not self.clipped and (self.clip_reason is not None or self.clip_box is not None):
            raise ValueError("Unclipped raster cannot claim a clip")
        if self.clip_box is not None and not self.clip_box.contains(self.source_coverage):
            raise ValueError("Source coverage must lie within the actual source clip box")
        for x,y in ((self.embedded_dpi_x,self.embedded_dpi_y),(self.placement_ppi_x,self.placement_ppi_y)):
            if (x is None)!=(y is None):
                raise ValueError("DPI/sampling metadata requires both axes or explicit unknown")
        if self.composition_status=="recorded" and not self.composition_refs:
            raise ValueError("Recorded composition needs provenance")
        if self.kind=="extracted_image_plane" and not self.image_occurrences:
            raise ValueError("Image plane needs occurrence identity")
        if self.kind=="resampled_raster" and self.parent_raster_hash is None:
            raise ValueError("Resample must preserve parent raster ancestry")
        corners=((self.source_coverage.x0,self.source_coverage.y0),
                    (self.source_coverage.x1,self.source_coverage.y1),
                    (self.source_coverage.x0,self.source_coverage.y1),
                    (self.source_coverage.x1,self.source_coverage.y0))
        if self.source_coverage_polygon is not None:
            points=tuple((p.x,p.y) for p in self.source_coverage_polygon)
            if (min(p[0] for p in points)!=self.source_coverage.x0 or
                    max(p[0] for p in points)!=self.source_coverage.x1 or
                    min(p[1] for p in points)!=self.source_coverage.y0 or
                    max(p[1] for p in points)!=self.source_coverage.y1):
                raise ValueError("Coverage bbox must bound the actual polygon")
            area=sum(x*y2-x2*y for (x,y),(x2,y2) in zip(points,points[1:]+points[:1],strict=True))
            if area==0:
                raise ValueError("Coverage polygon must have positive area")
            corners=points
        for x,y in corners:
            px,py = self.transform.apply(x,y)
            # Affine inversion accumulates binary floating-point roundoff at edges.
            # 32 ULP is an arithmetic envelope, not a pixel/geometry tolerance.
            eps=32*math.ulp(max(1.0,abs(px),abs(py),float(self.width),float(self.height)))
            if not (-eps<=px<=self.width+eps and -eps<=py<=self.height+eps):
                raise ValueError("Declared source coverage maps outside actual raster")
        self.transform.inverse()  # Reject inverses outside the finite coordinate domain.
        return self

    @property
    def creates_independent_evidence(self) -> bool:
        return False

    @property
    def inverse_transform(self) -> Affine:
        return self.transform.inverse()
