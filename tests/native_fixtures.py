"""Independent tiny PDF writer and analytic oracles; never imports product code/PDF SDK."""
import hashlib
import json
from pathlib import Path
import zlib
import struct


def rc4(key,data):
    """Test-writer-only legacy PDF Standard Security R2, never product cryptography."""
    state=list(range(256));j=0
    for i in range(256):
        j=(j+state[i]+key[i%len(key)])%256;state[i],state[j]=state[j],state[i]
    output=bytearray();i=j=0
    for byte in data:
        i=(i+1)%256;j=(j+state[i])%256;state[i],state[j]=state[j],state[i]
        output.append(byte^state[(state[i]+state[j])%256])
    return bytes(output)


def security():
    padding=bytes.fromhex("28bf4e5e4e758a4164004e56fffa01082e2e00b6d0683e802f0ca9fe6453697a")
    pad=lambda password:(password+padding)[:32]
    owner=rc4(hashlib.md5(pad(b"authored-owner")).digest()[:5],pad(b"authored-test-password"))
    identity=hashlib.md5(b"authored synthetic PDF encryption test").digest()
    key=hashlib.md5(pad(b"authored-test-password")+owner+struct.pack("<i",-4)+identity).digest()[:5]
    user=rc4(key,padding)
    dictionary=f"<< /Filter /Standard /V 1 /R 2 /Length 40 /O <{owner.hex()}> /U <{user.hex()}> /P -4 >>".encode()
    return key,identity,dictionary


def pdf_bytes(content, *, rotation=0, crop=(0, 0, 300, 400), images=False, signature=False, form=False, encrypted=False):
    if encrypted:
        key,identity,dictionary=security()
        content=rc4(hashlib.md5(key+b"\x05\x00\x00\x00\x00").digest()[:10],content)
    objects = [b"<< /Type /Catalog /Pages 2 0 R /PageLabels << /Nums [0 << /S /r /St 4 >>] >> >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"]
    page = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /CropBox [{' '.join(map(str,crop))}] "
            f"/Rotate {rotation} /Resources << /Font << /F1 4 0 R >> ").encode()
    if images:
        page += b"/XObject << /Im1 6 0 R /Im2 7 0 R >> "
    if form:page += b"/XObject << /Fm 6 0 R >> "
    page += b">> /Contents 5 0 R "
    if signature:
        page += b"/Annots [9 0 R] " if images else b"/Annots [6 0 R] "
    objects += [page+b">>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
                b"<< /Length "+str(len(content)).encode()+b" >>\nstream\n"+content+b"\nendstream"]
    if images:
        # Blue full plane; green half-opacity plane; explicit clip of top plane.
        for pixels, mask in ((bytes([0,0,255])*4,False),(bytes([0,255,0])*4,True)):
            data=zlib.compress(pixels)
            objects.append(b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "+
                           (b"/SMask 8 0 R " if mask else b"")+b"/Length "+str(len(data)).encode()+b" >>\nstream\n"+data+b"\nendstream")
        data=zlib.compress(bytes([128])*4)
        objects.append(b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length "+str(len(data)).encode()+b" >>\nstream\n"+data+b"\nendstream")
    if signature:
        objects.append(b"<< /Type /Annot /Subtype /Widget /FT /Sig /T (approval) /Rect [10 5 170 40] /F 4 >>")
    if form:
        form_text=text(20,100,"Nested text")
        objects.append(b"<< /Type /XObject /Subtype /Form /BBox [0 0 300 400] /Resources << /Font << /F1 4 0 R >> >> /Length "+str(len(form_text)).encode()+b" >>\nstream\n"+form_text+b"endstream")
    if encrypted:
        objects.append(dictionary)
        return serialize(objects,encrypt_ref=len(objects),identity=identity)
    return serialize(objects)


def serialize(objects,*,encrypt_ref=None,identity=None):
    out=bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets=[0]
    for n,obj in enumerate(objects,1):
        offsets.append(len(out));out.extend(f"{n} 0 obj\n".encode()+obj+b"\nendobj\n")
    xref=len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:out.extend(f"{off:010} 00000 n \n".encode())
    encryption=f" /Encrypt {encrypt_ref} 0 R /ID [<{identity.hex()}> <{identity.hex()}>]" if encrypt_ref else ""
    out.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R{encryption} >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(out)


def two_page_pdf(table):
    scan=b"q 300 0 0 400 0 0 cm /Im Do Q"
    pixels=zlib.compress(bytes([0,0,255])*4)
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 6 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /XObject << /Im 7 0 R >> >> /Contents 8 0 R >>",
        b"<< /Length "+str(len(table)).encode()+b" >>\nstream\n"+table+b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length "+str(len(pixels)).encode()+b" >>\nstream\n"+pixels+b"\nendstream",
        b"<< /Length "+str(len(scan)).encode()+b" >>\nstream\n"+scan+b"\nendstream"]
    return serialize(objects)


def text(x,y,s,size=12):
    return f"BT /F1 {size} Tf {x} {y} Td ({s}) Tj ET\n".encode("ascii")


def specimens():
    table=b"".join(text(x,y,s) for y,row in [(350,("Code","Item","Value")),(320,("001","Cash","1.234")),
                     (290,("001","Cash","(250)")),(260,("","Other","0"))]
                     for x,s in zip((20,90,210),row) if s)
    planes=b"q 300 0 0 400 0 0 cm /Im1 Do Q\nq 100 100 100 200 re W n 300 0 0 400 0 0 cm /Im2 Do Q\n"
    output={"native.pdf":pdf_bytes(table),"scan.pdf":pdf_bytes(planes,images=True),
            "mixed.pdf":pdf_bytes(planes+table,images=True),
            "signature.pdf":pdf_bytes(planes+text(15,15,"Signed by Test"),images=True,signature=True),
            "hidden.pdf":pdf_bytes(planes+b"BT /F1 12 Tf 3 Tr 20 320 Td (Hidden overlay 123) Tj ET",images=True),
            "truncated.pdf":b"%PDF-1.7\n1 0 obj << /Type /Catalog",
            "malformed.pdf":b"%PDF-1.7\nnot a structure\n%%EOF",
            "form.pdf":pdf_bytes(b"q /Fm Do Q",form=True),
            "metadata.pdf":pdf_bytes(text(20,380,"Company Test")+text(20,350,"Quarter 1 2026")+
                text(20,320,"Separate report")+text(20,290,"Unit VND")+text(20,260,"Ratio 12,5%")+text(20,10,"page 1")),
            "password.pdf":pdf_bytes(table,encrypted=True),
            "multipage.pdf":two_page_pdf(table),"invalid.pdf":b"not a PDF"}
    for rot in (0,90,180,270):
        output[f"rotation-{rot}.pdf"]=pdf_bytes(table,rotation=rot,crop=(10,20,290,380))
    return output


def expected_device(x,y,rotation,width,height,crop=(10,20,290,380)):
    # Independent ISO PDF rotation/crop arithmetic, no product transform.
    left,bottom,right,top=crop
    u=(x-left)/(right-left);v=(top-y)/(top-bottom)
    u,v={0:(u,v),90:(1-v,u),180:(1-u,1-v),270:(v,1-u)}[rotation]
    return u*width,v*height


def write_catalog(root: Path):
    root.mkdir(parents=True,exist_ok=True)
    records=[]
    for name,data in specimens().items():
        (root/name).write_bytes(data)
        records.append({"path":name,"sha256":hashlib.sha256(data).hexdigest(),"bytes":len(data)})
    manifest={"version":"0.1.0","origin":"authored synthetic PDF objects/xref; stdlib writer",
              "rights":"project-authored test fixtures; no real financial document content",
              "split":"development/regression","gold":False,"holdout":False,
              "oracle":"hand-authored strings and ISO crop/rotation arithmetic; alpha 128/255 pixel composition",
              "expected_rows":[["Code","Item","Value"],["001","Cash","1.234"],["001","Cash","(250)"],["","Other","0"]],
              "expected_pixels":{"outside_clip":[0,0,255],"inside_clip":[0,128,127]},"records":records}
    expected={"rows":manifest["expected_rows"],"pixels":manifest["expected_pixels"],
              "coordinate_oracle":"expected_device() in tests/native_fixtures.py, ISO crop/rotation arithmetic",
              "limits":"synthetic ASCII native text; no real financial truth or full semantic table oracle"}
    encoded=(json.dumps(expected,indent=2)+"\n").encode("ascii")
    (root/"expected.json").write_bytes(encoded)
    manifest["expected_sha256"]=hashlib.sha256(encoded).hexdigest()
    manifest["approval_status"]="UNREVIEWED"
    manifest["reviewer_approval"]=None
    manifest["generator"]="tests/native_fixtures.py"
    (root/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    return manifest
