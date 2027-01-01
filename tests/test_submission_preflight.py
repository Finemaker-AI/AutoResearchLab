"""Synthetic format fixtures; no PDF visual/certification claim."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile
import pytest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject, NumberObject, ArrayObject
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import submission_preflight as gate

def asset(root,name,data):
    p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
    return {"path":name,"sha256":hashlib.sha256(data).hexdigest()}

def pdf_bytes(*,size=9.96264, width=612, embedded=True, anonymous=True):
    w=PdfWriter();p=w.add_blank_page(width=width,height=792)
    N=NameObject; stream=DecodedStreamObject()
    stream.set_data(b"synthetic placeholder font program, not a valid rendered font")
    descriptor=DictionaryObject({N("/Type"):N("/FontDescriptor"),N("/FontName"):N("/Helvetica")})
    if embedded:descriptor[N("/FontFile")]=w._add_object(stream)
    font=DictionaryObject({N("/Type"):N("/Font"),N("/Subtype"):N("/Type1"),N("/BaseFont"):N("/Helvetica"),
                           N("/Encoding"):N("/WinAnsiEncoding"),N("/FontDescriptor"):w._add_object(descriptor)})
    p[N("/Resources")]=DictionaryObject({N("/Font"):DictionaryObject({N("/F1"):w._add_object(font)})})
    b=DecodedStreamObject()
    anonymous_line="Anonymous Submission." if anonymous else "Identifying phrase absent."
    b.set_data(f"BT /F1 {size} Tf 70 700 Td ({anonymous_line}) Tj 0 -15 Td (Body text refers to supplement.) Tj ET".encode())
    p[N("/Contents")]=w._add_object(b)
    out=io.BytesIO();w.write(out);return out.getvalue()

def policy(root):
    return {"schema":1,"venue":"Synthetic conference","track":"toy","official_url":"https://example.org/venue",
        "checked_date":"2026-01-01","official_snapshot":asset(root,"policy_snapshot.txt",b"synthetic"),
        "template_url":"https://example.org/template","template_version":"test",
        "template_source":asset(root,"template.cls",b"synthetic template"),"format_notes":"test",
        "heading_style":"template","line_number_rule":"template","margin_notes":"template",
        "paper_size_bp":[612,792],"pages":{"min":1,"max":1},"anonymous":True,
        "anonymous_phrase":"Anonymous Submission.","forbidden_strings":["PrivateName"],
        "typography":{"body":{"size":10,"unit":"tex_pt","min_samples":1,"every_page":True}},
        "supplement":{"venue":"optional","project_required":True,"max_zip_bytes":100000,
                      "max_uncompressed_bytes":200000,"max_members":10,"manifest_required":True,"planned_items":{"evidence":"synthetic evidence"}},
        "external_certification_required":False}

def zip_data(files,with_manifest=True):
    files=dict(files)
    if with_manifest:
        files["SHA256SUMS"]="".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n,b in sorted(files.items())).encode()
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
        for n,b in files.items():z.writestr(n,b)
    return out.getvalue()

def fixture(root, main_data=None):
    p=policy(root)
    record={"schema":1,"policy":asset(root,"venue_policy.json",json.dumps(p).encode()),
            "submission_dir":"submission","main":asset(root,"submission/main.pdf", main_data or pdf_bytes()),
            "supplement":asset(root,"submission/supplemental.zip",zip_data({"appendix.txt":b"synthetic evidence"})),
            "font_samples":[{"role":"body","page":1,"text":"Body text refers to supplement."}],
            "supplement_references":[{"page":1,"main_excerpt":"Body text refers to supplement.","member":"appendix.txt",
                                      "supports":"synthetic fixture"}],
            "planned_supplement_coverage":{"evidence":{"member":"appendix.txt","details":"synthetic evidence"}},
            "external_certification":{"status":"not_run","notes":"test only"}}
    record["review"]={"mode":"independent_agent","reviewer":"synthetic reviewer","notes":"fixture, no actual certification",
        "receipt":asset(root,"review.txt",b"synthetic review"),"reviewed_digest":gate.digest(record),**{k:True for k in gate.CHECKS}}
    return record

def test_real_cli_and_tex_conversion(tmp_path):
    r=fixture(tmp_path)
    assert abs(gate.size_bp({"size":10,"unit":"tex_pt"})-9.96264)<.001
    result=gate.validate(tmp_path,r);assert result["zip_members"]==2 and result["external_certification"]=="not_run"
    (tmp_path/"submission_preflight.json").write_text(json.dumps(r),encoding="utf-8")
    for action in ("policy","digest","check"):
        assert subprocess.run([sys.executable,gate.__file__,action,"--root",str(tmp_path)],capture_output=True).returncode==0

@pytest.mark.parametrize("case,match",[
    ("wrong_size","font size"),("wrong_paper","dimensions"),("unembedded","unembedded"),
    ("not_anon","anonymous phrase"),("unknown_sample","not found"),("missing_ref","references"),
    ("missing_member","member absent"),("bad_path","unsafe"),("case_collision","collision"),
    ("missing_manifest","manifest"),("large_zip","exceeds"),("malformed_zip","ZIP"),
    ("private","private identifier"),("stale_main","stale artifact"),("extra_file","unexpected files"),
    ("required_missing","required supplement"),("external","certification"),("self","independent"),
    ("stale_review","stale submission"),("no_review","independent package")])
def test_reject(tmp_path,case,match):
    main=pdf_bytes(size=9) if case=="wrong_size" else pdf_bytes(width=595) if case=="wrong_paper" else (
        pdf_bytes(embedded=False) if case=="unembedded" else pdf_bytes(anonymous=False) if case=="not_anon" else None)
    r=fixture(tmp_path,main)
    if case=="unknown_sample":r["font_samples"][0]["text"]="missing"
    elif case=="missing_ref":r["supplement_references"]=[]
    elif case=="missing_member":r["supplement_references"][0]["member"]="wrong.txt"
    elif case in ("bad_path","case_collision","missing_manifest","private","malformed_zip"):
        files={"appendix.txt":b"synthetic"}
        if case=="bad_path":files["../evil.txt"]=b"x"
        elif case=="case_collision":files["Appendix.txt"]=b"y"
        elif case=="private":files["appendix.txt"]=b"PrivateName"
        b=zip_data(files,case!="missing_manifest")
        if case=="malformed_zip":b=b"not a zip"
        r["supplement"]=asset(tmp_path,"submission/supplemental.zip",b)
    elif case=="large_zip":
        p=json.loads((tmp_path/"venue_policy.json").read_text());p["supplement"]["max_zip_bytes"]=1
        r["policy"]=asset(tmp_path,"venue_policy.json",json.dumps(p).encode())
    elif case=="stale_main":(tmp_path/r["main"]["path"]).write_bytes(b"changed")
    elif case=="extra_file":asset(tmp_path,"submission/private-review.txt",b"not for submission")
    elif case=="required_missing":r["supplement"]=None
    elif case=="external":r["external_certification"]["status"]="failed"
    elif case=="self":r["review"]["mode"]="self"
    elif case=="stale_review":r["external_certification"]["notes"]="changed"
    elif case=="no_review":del r["review"]
    if case=="malformed_zip":
        with pytest.raises(zipfile.BadZipFile):gate.validate(tmp_path,r)
    else:
        with pytest.raises(ValueError,match=match):gate.validate(tmp_path,r)

def test_optional_venue_without_project_requirement(tmp_path):
    r=fixture(tmp_path);p=json.loads((tmp_path/"venue_policy.json").read_text())
    p["supplement"]["project_required"]=False;p["supplement"]["planned_items"]={}
    r["policy"]=asset(tmp_path,"venue_policy.json",json.dumps(p).encode())
    (tmp_path/r["supplement"]["path"]).unlink();r["supplement"]=None;r["supplement_references"]=[];r["planned_supplement_coverage"]={}
    r["review"]["reviewed_digest"]=gate.digest(r)
    assert gate.validate(tmp_path,r)["zip_members"]==0


def test_required_supplement_plan_and_same_version_coverage(tmp_path):
    r=fixture(tmp_path)
    p=json.loads((tmp_path/"venue_policy.json").read_text())
    p["supplement"]["planned_items"]={}
    with pytest.raises(ValueError,match="needs a plan"):
        gate.validate_policy(tmp_path,p)
    r["planned_supplement_coverage"]={}
    with pytest.raises(ValueError,match="plan coverage"):
        gate.validate(tmp_path,r)


@pytest.mark.parametrize("case,match",[("symlink","symlink"),("bad_manifest","manifest mismatch"),
                                      ("compressed_private","private identifier"),("compressed_limit","compressed text")])
def test_archive_extra_safety(tmp_path,case,match):
    import gzip,stat
    r=fixture(tmp_path)
    if case=="symlink":
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as z:
            link=zipfile.ZipInfo("link.txt");link.create_system=3;link.external_attr=(stat.S_IFLNK|0o777)<<16
            z.writestr(link,b"target.txt")
        b=out.getvalue()
    elif case=="bad_manifest":
        b=zip_data({"appendix.txt":b"synthetic evidence","SHA256SUMS":b"0"*64+b"  appendix.txt\n"},False)
    elif case=="compressed_private":
        b=zip_data({"appendix.txt":b"test","records.jsonl.gz":gzip.compress(b"PrivateName")})
    else:
        p=json.loads((tmp_path/"venue_policy.json").read_text());p["supplement"]["max_uncompressed_bytes"]=500
        r["policy"]=asset(tmp_path,"venue_policy.json",json.dumps(p).encode())
        b=zip_data({"appendix.txt":b"test","records.jsonl.gz":gzip.compress(b"x"*1000)})
    r["supplement"]=asset(tmp_path,"submission/supplemental.zip",b)
    with pytest.raises(ValueError,match=match):gate.validate(tmp_path,r)


def test_zip_crc_integrity(tmp_path):
    r=fixture(tmp_path)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_STORED) as z:z.writestr("appendix.txt",b"original-test-content")
    b=buf.getvalue().replace(b"original-test-content",b"modified-test-content")
    r["supplement"]=asset(tmp_path,"submission/supplemental.zip",b)
    with pytest.raises(zipfile.BadZipFile,match="CRC"):gate.validate(tmp_path,r)


def test_new_submission_requires_reviewed_exact_pair(tmp_path):
    from test_peer_review_revision import fixture as peer_fixture
    r=fixture(tmp_path)
    (tmp_path/"peer_review_required.json").write_text('{"schema":2,"required":true}',encoding="utf-8")
    with pytest.raises(ValueError,match="require submission schema 2"):
        gate.validate(tmp_path,r)
    r["schema"]=2
    with pytest.raises(ValueError,match="peer-review revision record missing"):
        gate.validate(tmp_path,r)
    peer=peer_fixture(tmp_path,r["main"],r["supplement"])
    r["peer_review_revision"]=asset(tmp_path,"peer_review_revision.json",json.dumps(peer).encode())
    r["review"]["reviewed_digest"]=gate.digest(r)
    assert gate.validate(tmp_path,r)["zip_members"]==2
    peer["rounds"][0]["rechecks"][0]["decisions"][0]["status"]="unresolved"
    r["peer_review_revision"]=asset(tmp_path,"peer_review_revision.json",json.dumps(peer).encode())
    r["review"]["reviewed_digest"]=gate.digest(r)
    with pytest.raises(ValueError,match="unresolved critical"):
        gate.validate(tmp_path,r)


def test_inherited_project_review_marker(tmp_path):
    (tmp_path/"peer_review_required.json").write_text('{"schema":2,"required":true}',encoding="utf-8")
    paper=tmp_path/"paper";paper.mkdir()
    r=fixture(paper)
    with pytest.raises(ValueError,match="require submission schema 2"):
        gate.validate(paper,r)


def test_schema_three_evidence_readiness_binding(tmp_path):
    from test_peer_review_revision import fixture as peer_fixture
    from test_evidence_readiness import fixture as evidence_fixture
    r=fixture(tmp_path)
    (tmp_path/"evidence_readiness_required.json").write_text('{"schema":3,"required":true}',encoding="utf-8")
    r["schema"]=2
    peer=peer_fixture(tmp_path,r["main"],r["supplement"])
    r["peer_review_revision"]=asset(tmp_path,"peer_review_revision.json",json.dumps(peer).encode())
    r["review"]["reviewed_digest"]=gate.digest(r)
    with pytest.raises(ValueError,match="require submission schema 3"):
        gate.validate(tmp_path,r)
    r["schema"]=3
    with pytest.raises(ValueError,match="evidence-readiness record missing"):
        gate.validate(tmp_path,r)
    ev=evidence_fixture(tmp_path,r["main"],r["supplement"])
    r["evidence_readiness"]=asset(tmp_path,"evidence_readiness.json",json.dumps(ev).encode())
    r["review"]["reviewed_digest"]=gate.digest(r)
    assert gate.validate(tmp_path,r)["zip_members"]==2
    ev["status"]="pending"
    r["evidence_readiness"]=asset(tmp_path,"evidence_readiness.json",json.dumps(ev).encode())
    r["review"]["reviewed_digest"]=gate.digest(r)
    with pytest.raises(ValueError,match="evidence-readiness pending"):
        gate.validate(tmp_path,r)


def test_schema_four_requires_reporting_and_strong_review(tmp_path):
    from test_peer_review_revision import fixture as peer_fixture,upgrade_strong
    from test_evidence_readiness import fixture as evidence_fixture
    from test_manuscript_reporting import fixture as reporting_fixture
    r=fixture(tmp_path)
    (tmp_path/"manuscript_reporting_required.json").write_text('{"schema":4,"required":true}',encoding="utf-8")
    r["schema"]=3
    peer=peer_fixture(tmp_path,r["main"],r["supplement"])
    r["peer_review_revision"]=asset(tmp_path,"peer_review_revision.json",json.dumps(peer).encode())
    ev=evidence_fixture(tmp_path,r["main"],r["supplement"])
    r["evidence_readiness"]=asset(tmp_path,"evidence_readiness.json",json.dumps(ev).encode())
    r["review"]["reviewed_digest"]=gate.digest(r)
    with pytest.raises(ValueError,match="require submission schema 4"):
        gate.validate(tmp_path,r)
    r["schema"]=4
    with pytest.raises(ValueError,match="Strong Accept peer-review schema 2"):
        gate.validate(tmp_path,r)
    upgrade_strong(tmp_path,peer)
    r["peer_review_revision"]=asset(tmp_path,"peer_review_revision.json",json.dumps(peer).encode())
    with pytest.raises(ValueError,match="reporting record missing"):
        gate.validate(tmp_path,r)
    rp=reporting_fixture(tmp_path,r["main"],r["supplement"],seed_applicable=False)
    r["manuscript_reporting"]=asset(tmp_path,"manuscript_reporting.json",json.dumps(rp).encode())
    r["review"]["reviewed_digest"]=gate.digest(r)
    assert gate.validate(tmp_path,r)["zip_members"]==2
