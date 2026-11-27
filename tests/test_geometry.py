import math

import pytest
from pydantic import ValidationError

from finagent.contracts.geometry import Box, Affine, PageGeometry, RasterProvenance
from finagent.contracts.identity import PageRef, SourceRef

def page():
    return PageRef(source=SourceRef(tenant_id="tenant1",document_id="doc1",source_id="src1",
        revision_id="rev1",sha256="a"*64,byte_length=42),page_id="page1",
        physical_index=0,physical_number=1,printed_label="iv")

@pytest.mark.parametrize("coords",[(0,0,10,20),(10,20,110,220),(-5,-4,0,0)])
def test_box_valid(coords):
    b=Box(x0=coords[0],y0=coords[1],x1=coords[2],y1=coords[3])
    assert b.width==coords[2]-coords[0]

@pytest.mark.parametrize("coords",[(0,0,0,10),(1,0,0,10),(0,1,1,0),(0,0,float("nan"),1),(False,0,1,1)])
def test_box_invalid(coords):
    with pytest.raises(ValidationError):
        Box(x0=coords[0],y0=coords[1],x1=coords[2],y1=coords[3])

@pytest.mark.parametrize("rotation,expected",[
    (0,(20,30)),(90,(70,20)),(180,(180,70)),(270,(30,180)),
])
def test_rotation_with_independent_corner_oracle(rotation,expected):
    transform=Affine.rotation(rotation,width=200,height=100)
    assert transform.apply(20,30)==pytest.approx(expected)
    assert transform.inverse().apply(*expected)==pytest.approx((20,30))

def test_nonzero_crop_and_roundtrip():
    media=Box(x0=0,y0=0,x1=600,y1=800)
    crop=Box(x0=20,y0=30,x1=580,y1=770)
    geometry=PageGeometry(page=page(),media_box=media,crop_box=crop,pdf_rotation=90,display_orientation="landscape")
    assert geometry.crop_box.x0==20 and geometry.page.printed_label=="iv"
    transform=Affine(a=0,b=2,c=-2,d=0,e=1540,f=-40)
    assert transform.apply(20,30)==pytest.approx((1480,0))
    for point in ((20,30),(100,200),(580,770)):
        assert transform.inverse().apply(*transform.apply(*point))==pytest.approx(point)

def test_singular_and_bad_page():
    with pytest.raises(ValidationError):
        Affine(a=1,b=2,c=2,d=4,e=0,f=0)
    with pytest.raises(ValidationError):
        PageGeometry(page=page(),media_box=Box(x0=0,y0=0,x1=100,y1=200),
                     crop_box=Box(x0=0,y0=0,x1=101,y1=200),pdf_rotation=0,display_orientation="portrait")
    with pytest.raises(ValidationError):
        page().validated_copy(physical_number=2)

def raster(**updates):
    data=dict(raster_id="raster1",page=page(),kind="composed_page_raster",sha256="b"*64,
        width=400,height=200,channels=3,stride_bytes=1200,render_dpi_x=144,render_dpi_y=144,
        embedded_dpi_x=96,embedded_dpi_y=96,placement_ppi_x=200,placement_ppi_y=200,
        source_space="original-page",raster_space="raster-pixels",
        transform=Affine(a=2,b=0,c=0,d=2,e=0,f=0),
        source_coverage=Box(x0=0,y0=0,x1=200,y1=100),clipped=False,
        composition_status="recorded",composition_refs=("renderer-synthetic-v1",),image_occurrences=())
    return RasterProvenance(**(data|updates))

def test_raster_dpi_coverage_are_distinct():
    r=raster()
    assert (r.embedded_dpi_x,r.placement_ppi_x,r.render_dpi_x)==(96,200,144)
    assert r.width==400 and not r.creates_independent_evidence
    assert not raster(kind="extracted_image_plane",image_occurrences=("xref-1",)).creates_independent_evidence
    with pytest.raises(ValidationError):
        raster(clipped=True)
    with pytest.raises(ValidationError):
        raster(stride_bytes=100)
    with pytest.raises(ValidationError):
        raster(width=True)

@pytest.mark.property
def test_affine_roundtrip_many_points():
    for a in (0.25,1,3):
        t=Affine(a=a,b=0.5,c=-0.5,d=2,e=7,f=-11)
        for x,y in ((-1,-1),(0,0),(2,10),(1000,-500)):
            assert t.inverse().apply(*t.apply(x,y))==pytest.approx((x,y),abs=1e-8)
