"""Validate a private venue policy and final anonymous submission package.

This is a bounded file/record consistency check, not venue or scientific certification.
"""
from __future__ import annotations
import argparse
from datetime import date
import hashlib
import gzip
import io
import json
import math
from pathlib import Path, PurePosixPath
import re
import stat
import unicodedata
from urllib.parse import urlsplit
import zipfile
from claim_review import artifact, nonempty, require
from peer_review_revision import validate as validate_peer_review
from evidence_readiness import validate as validate_evidence_readiness
from manuscript_reporting import validate as validate_reporting

CHECKS = ("official_current", "template_source", "all_typography", "page_layout",
          "section_heading_style", "line_numbers", "anonymity", "supplement_content",
          "scientific_scope", "rights_and_privacy")
WORD_LIMIT = 100_000_000  # bounded individual PDF/ZIP processing safety, not a venue policy

def fields(obj, names, label):
    require(isinstance(obj, dict) and all(nonempty(obj.get(n)) for n in names),
            f"{label}: required explanation missing")

def norm(s):
    return " ".join(unicodedata.normalize("NFKC", str(s)).split())

def safe_rel(name):
    require(nonempty(name) and "\\" not in name and ":" not in name and "\x00" not in name,
            "unsafe relative name")
    p = PurePosixPath(name)
    require(not p.is_absolute() and p.as_posix() == name and p.parts
            and all(k not in (".", "..") and not k.endswith((".", " ")) and not re.search(r'[<>|?*"\x00-\x1f]',k) for k in p.parts),
            "unsafe normalized relative name")
    require(all(not re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])",
                                 k.split(".")[0]) for k in p.parts), "reserved filename")
    return p

def official_url(value):
    require(nonempty(value), "official venue URL required")
    u=urlsplit(value)
    require(u.scheme=="https" and bool(u.hostname) and not u.username and not u.password,
            "verified HTTPS official URL required")

def positive(x):
    return type(x) in (int,float) and math.isfinite(x) and x>0

def validate_policy(root, policy):
    require(isinstance(policy,dict) and type(policy.get("schema")) is int
            and policy["schema"]==1, "venue policy schema 1 required")
    fields(policy,("venue","track","official_url","checked_date","template_version",
                   "template_url","format_notes","heading_style","line_number_rule"),"venue policy")
    official_url(policy["official_url"]); official_url(policy["template_url"])
    require(date.fromisoformat(policy["checked_date"]) <= date.today(),"future policy check date")
    snapshot=artifact(root,policy.get("official_snapshot"),"official formatting snapshot")
    template=policy.get("template_source")
    if template is not None:
        source=artifact(root,template,"actual official template/source")
        require(source != snapshot,"template and policy snapshot must be distinct")
    else:
        require(nonempty(policy.get("no_template_reason")),"template source or explicit reason required")
    size=policy.get("paper_size_bp")
    require(isinstance(size,list) and len(size)==2 and all(positive(v) for v in size),"page size in PDF bp required")
    bounds=policy.get("pages")
    require(isinstance(bounds,dict) and type(bounds.get("min")) is int and type(bounds.get("max")) is int
            and 1<=bounds["min"]<=bounds["max"],"page limits required")
    margin=policy.get("margin_notes")
    require(nonempty(margin),"actual template margin rule required")
    anonymity=policy.get("anonymous")
    require(type(anonymity) is bool,"anonymous requirement explicit")
    if anonymity:
        require(nonempty(policy.get("anonymous_phrase")),"anonymous phrase required")
    forbidden=policy.get("forbidden_strings",[])
    require(isinstance(forbidden,list) and all(nonempty(x) for x in forbidden),"private prohibited strings list")
    typography=policy.get("typography")
    require(isinstance(typography,dict) and "body" in typography,"body typography policy required")
    for role,spec in typography.items():
        require(nonempty(role) and isinstance(spec,dict) and positive(spec.get("size"))
                and spec.get("unit") in ("tex_pt","pdf_bp"),"nominal type size and unit required")
        require(type(spec.get("min_samples")) is int and spec["min_samples"]>=1,"role coverage required")
        require(type(spec.get("every_page",False)) is bool,"every-page coverage flag invalid")
        require(positive(spec.get("tolerance_bp",.08)) and spec.get("tolerance_bp",.08)<=.5,
                "font size tolerance must be positive and at most .5 PDF bp")
    supplement=policy.get("supplement")
    require(isinstance(supplement,dict) and supplement.get("venue") in ("optional","required","prohibited")
            and type(supplement.get("project_required")) is bool,"supplement policy required")
    require(not(supplement["venue"]=="prohibited" and supplement["project_required"]),"conflicting supplement policy")
    if supplement["venue"]!="prohibited":
        for key in ("max_zip_bytes","max_uncompressed_bytes","max_members"):
            require(type(supplement.get(key)) is int and supplement[key]>0,"bounded ZIP policy required")
        require(supplement["max_zip_bytes"]<=WORD_LIMIT and supplement["max_uncompressed_bytes"]<=WORD_LIMIT
                and supplement["max_members"]<=10000,"package exceeds checker safety cap")
        require(type(supplement.get("manifest_required")) is bool,"manifest requirement explicit")
    planned=supplement.get("planned_items",{})
    require(isinstance(planned,dict) and all(nonempty(k) and nonempty(v) for k,v in planned.items()),
            "supplement plan must name each anticipated evidence item")
    require(not(supplement["venue"]=="required" or supplement["project_required"]) or bool(planned),
            "required supplement needs a plan before manuscript drafting")
    require(supplement["venue"]!="prohibited" or not planned,"prohibited supplement cannot be planned")
    require(type(policy.get("external_certification_required")) is bool,"external certification status rule required")
    return policy

def size_bp(spec):
    return spec["size"] * 72/72.27 if spec["unit"]=="tex_pt" else spec["size"]

def privacy(value,policy,label):
    s=norm(value).casefold()
    require(all(norm(term).casefold() not in s for term in policy.get("forbidden_strings",[])),
            f"{label}: configured private identifier encountered")
    require(not re.search(r"(?i)([a-z]:[\\/]users[\\/][^\s/\\]+|/Users/[^\s/]+|-----BEGIN (?:RSA |OPENSSH )?PRIVATE KEY-----|github_pat_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,})",str(value)),
            f"{label}: possible private path or credential")

def examine_pdf(data, policy, label, *, main=False):
    from pypdf import PdfReader
    require(len(data)<=WORD_LIMIT,"PDF exceeds checker safety cap")
    r=PdfReader(io.BytesIO(data),strict=False)
    require(not r.is_encrypted and len(r.pages)>0,f"{label}: encrypted or empty PDF")
    fonts={}; visited=set(); spans=[]; page_text=[]
    def scan(res):
        if not res:return
        res=res.get_object()
        fmap=res.get("/Font")
        if fmap:
            for ref in fmap.get_object().values():
                f=ref.get_object(); d=f["/DescendantFonts"][0].get_object() if f.get("/DescendantFonts") else f
                fd=d.get("/FontDescriptor",{}); fd=fd.get_object() if hasattr(fd,"get_object") else fd
                embedded=any(k in fd and hasattr(fd[k].get_object(),"get_data")
                             and bool(fd[k].get_object().get_data())
                             for k in ("/FontFile","/FontFile2","/FontFile3")) or (
                    f.get("/Subtype")=="/Type3" and bool(f.get("/CharProcs")))
                key=str(f.get("/BaseFont","unnamed"))
                fonts[key]=fonts.get(key,True) and embedded
        xmap=res.get("/XObject")
        if xmap:
            for ref in xmap.get_object().values():
                key=getattr(ref,"idnum",id(ref))
                if key not in visited:
                    visited.add(key);scan(ref.get_object().get("/Resources"))
    for j,p in enumerate(r.pages,1):
        if main:
            for box in (p.mediabox,p.cropbox):
                require(all(abs(float(v)-target)<=.5 for v,target in
                            zip((box.width,box.height),policy["paper_size_bp"])),"paper dimensions differ from venue")
            require(p.rotation%360==0,"rotated main manuscript page")
        scan(p.get("/Resources"))
        def visit(text,cm,tm,font,fs):
            if text.strip():
                x=tm[2]*cm[0]+tm[3]*cm[2]; y=tm[2]*cm[1]+tm[3]*cm[3]
                spans.append((j,norm(text),float(fs)*math.hypot(x,y),
                              str(font.get("/BaseFont","")) if font else ""))
        text=p.extract_text(visitor_text=visit if main else None)
        page_text.append(norm(text));privacy(text,policy,label+" page text")
        require(not p.get("/AA"),f"{label}: unexpected page actions")
        annotations=p.get("/Annots")
        if annotations:
            for ref in annotations.get_object():
                ann=ref.get_object()
                require(str(ann.get("/Subtype")) not in ("/FileAttachment","/RichMedia","/Screen","/Movie","/Sound")
                        and not ann.get("/AA"),f"{label}: unexpected attachment or active annotation")
                act=ann.get("/A")
                if act:
                    act=act.get_object(); kind=act.get("/S")
                    require(kind in ("/URI","/GoTo"),f"{label}: unexpected PDF action")
                    if kind=="/URI":
                        u=str(act.get("/URI",""));privacy(u,policy,label+" hyperlink")
                        require(urlsplit(u).scheme in ("https","http"),f"{label}: non-web external link")
    require(all(fonts.values()) and (not main or bool(fonts)),f"{label}: unembedded fonts or no main text font")
    privacy(str(r.metadata),policy,label+" metadata")
    if r.xmp_metadata: privacy(str(r.xmp_metadata.stream.get_data()),policy,label+" XMP")
    names=r.trailer["/Root"].get("/Names")
    if names:
        names=names.get_object()
        require(not any(k in names for k in ("/JavaScript","/EmbeddedFiles")),f"{label}: embedded files or JavaScript")
    require(not r.trailer["/Root"].get("/AA"),f"{label}: unexpected document actions")
    opening=r.trailer["/Root"].get("/OpenAction")
    if opening and hasattr(opening.get_object(),"get"):
        require(opening.get_object().get("/S") in (None,"/GoTo"),f"{label}: unsafe open action")
    if main:
        bounds=policy["pages"];require(bounds["min"]<=len(r.pages)<=bounds["max"],"main page count outside venue/project policy")
        if policy["anonymous"]:
            require(norm(policy["anonymous_phrase"]) in " ".join(page_text),"required anonymous phrase missing")
    return spans,page_text,fonts

def sample_fonts(spans,policy,samples,pages):
    require(isinstance(samples,list) and bool(samples),"actual PDF typography samples required")
    observed={role:set() for role in policy["typography"]}
    seen=set(); out=[]
    for s in samples:
        fields(s,("role","text"),"font sample")
        role=s["role"]; page=s.get("page")
        require(role in observed and type(page) is int and 1<=page<=pages,"font sample role/page invalid")
        target=norm(s["text"]); require((role,page,target) not in seen,"duplicate font sample")
        seen.add((role,page,target))
        hits=[(n,f) for i,t,n,f in spans if i==page and target in t]
        require(bool(hits),"font sample text not found in actual PDF span")
        spec=policy["typography"][role]; expected=size_bp(spec)
        require(all(abs(n-expected)<=spec.get("tolerance_bp",.08) for n,_ in hits),
                f"{role}: effective PDF font size differs from nominal policy")
        if spec.get("font_family_contains"):
            require(all(spec["font_family_contains"].casefold() in family.casefold() for _,family in hits),
                    f"{role}: sampled font family differs")
        observed[role].add((page,target));out.append({"role":role,"page":page,"effective_bp":[round(n,4) for n,_ in hits]})
    for role,rows in observed.items():
        spec=policy["typography"][role]
        require(len(rows)>=spec["min_samples"],f"{role}: inadequate typography sample coverage")
        if spec.get("every_page"):require({p for p,_ in rows}==set(range(1,pages+1)),f"{role}: each page requires sample")
    return out

def inspect_zip(path,policy):
    s=policy["supplement"]; require(path.stat().st_size<=s["max_zip_bytes"],"supplement ZIP exceeds policy")
    with zipfile.ZipFile(path) as z:
        infos=z.infolist(); require(0<len(infos)<=s["max_members"],"supplement ZIP member limit")
        require(sum(i.file_size for i in infos)<=s["max_uncompressed_bytes"],"supplement uncompressed size limit")
        names={}; hashes={};files={}
        for info in infos:
            name=info.filename; safe_rel(name);privacy(name,policy,"ZIP member")
            require(not info.is_dir() and stat.S_IFMT(info.external_attr>>16) in (0,stat.S_IFREG)
                    and not(info.flag_bits&1),"ZIP directory, symlink, special or encrypted member")
            key=unicodedata.normalize("NFC",name).casefold()
            require(key not in names,"ZIP duplicate/case collision")
            names[key]=name
        for key in names:
            parts=key.split("/")
            require(all("/".join(parts[:i]) not in names for i in range(1,len(parts))),"ZIP file/directory collision")
        remaining=s["max_uncompressed_bytes"]-sum(i.file_size for i in infos)
        for info in infos:
            data=z.read(info);require(len(data)==info.file_size,"ZIP member length/CRC mismatch")
            name=info.filename;hashes[name]=hashlib.sha256(data).hexdigest();files[name]=data
            if name.lower().endswith(".pdf"):examine_pdf(data,policy,name)
            elif name.lower().endswith((".jsonl.gz",".csv.gz",".txt.gz",".log.gz")):
                with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
                    extracted=gz.read(remaining+1)
                require(len(extracted)<=remaining,"compressed text exceeds bounded review budget")
                remaining-=len(extracted);privacy(extracted.decode("utf-8",errors="replace"),policy,name)
            elif name.lower().endswith((".txt",".md",".tex",".py",".csv",".json",".jsonl",".xml",".html",".yaml",".yml",".c",".cpp",".sh",".ps1",".drawio",".log",".sha256")):
                privacy(data.decode("utf-8",errors="replace"),policy,name)
        if s["manifest_required"] or "SHA256SUMS" in files:
            require("SHA256SUMS" in files,"ZIP checksum manifest required")
            manifest={}
            for line in files["SHA256SUMS"].decode("utf-8").splitlines():
                match=re.fullmatch(r"([0-9a-fA-F]{64})  (.+)",line)
                require(match is not None,"invalid ZIP checksum manifest entry")
                h,name=match.groups();safe_rel(name);require(name not in manifest,"duplicate manifest member")
                manifest[name]=h.lower()
            require(manifest=={n:h for n,h in hashes.items() if n!="SHA256SUMS"},"ZIP checksum manifest mismatch")
    return hashes

def digest(record):
    return hashlib.sha256(json.dumps({k:v for k,v in record.items() if k!="review"},
                    sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def validate(root,record,manuscript=None,*,approvals=True,require_supplement=False,require_peer_review=False,require_evidence_readiness=False,require_manuscript_reporting=False):
    require(isinstance(record,dict) and type(record.get("schema")) is int and record["schema"] in (1,2,3,4),
            "submission record schema 1/2/3 (historical) or 4 required")
    pp=artifact(root,record.get("policy"),"venue policy")
    policy=validate_policy(root,json.loads(pp.read_text(encoding="utf-8-sig")))
    rel=safe_rel(record.get("submission_dir")); folder=root.joinpath(*rel.parts)
    require(folder.is_dir() and folder.resolve().is_relative_to(root.resolve()) and not folder.is_symlink(),
            "clean submission directory required")
    main=artifact(root,record.get("main"),"main PDF")
    require(main.parent==folder and main.name=="main.pdf","main.pdf must be in submission directory")
    if manuscript is not None:require(record["main"]==manuscript,"submission PDF differs from reviewed manuscript")
    supp=record.get("supplement")
    s=policy["supplement"]
    require(not(s["venue"]=="prohibited" and supp is not None),"supplement prohibited")
    require(not(s["venue"]=="required" or s["project_required"] or require_supplement) or supp is not None,"required supplement missing")
    peer=record.get("peer_review_revision")
    # A portable project may pass a nested paper directory as --root.
    marked=False
    evidence_marked=False
    reporting_marked=False
    for parent in (root,*root.parents):
        if (parent/"manuscript_reporting_required.json").exists():
            reporting_marked=True
        if (parent/"evidence_readiness_required.json").exists():
            evidence_marked=True
        if (parent/"peer_review_required.json").exists():
            marked=True
        if parent.name=="research" or (parent/".git").exists():break
    require(not (require_peer_review or marked) or record["schema"]>=2,
            "new manuscripts require submission schema 2")
    require(record["schema"]==1 or peer is not None,"required peer-review revision record missing")
    if peer is not None:
        peer_path=artifact(root,peer,"peer-review revision record")
        require(peer_path.parent!=folder,"private peer review must remain outside submission directory")
        validate_peer_review(root,json.loads(peer_path.read_text(encoding="utf-8-sig")),record["main"],supp,bind_package=True,require_strong=record["schema"]>=4)
    ev=record.get("evidence_readiness")
    require(not (require_evidence_readiness or evidence_marked) or record["schema"]>=3,
            "new manuscripts require submission schema 3")
    require(record["schema"]<3 or ev is not None,"required evidence-readiness record missing")
    if ev is not None:
        ev_path=artifact(root,ev,"evidence-readiness record")
        require(ev_path.parent!=folder,"private evidence-readiness must remain outside submission directory")
        validate_evidence_readiness(root,json.loads(ev_path.read_text(encoding="utf-8-sig")),record["main"],supp,bind_package=True)
    reporting=record.get("manuscript_reporting")
    require(not (require_manuscript_reporting or reporting_marked) or record["schema"]==4,
            "new manuscripts require submission schema 4")
    require(record["schema"]<4 or reporting is not None,"required manuscript reporting record missing")
    if reporting is not None:
        rp=artifact(root,reporting,"manuscript reporting record")
        require(rp.parent!=folder,"private manuscript reporting record must remain outside submission directory")
        validate_reporting(root,json.loads(rp.read_text(encoding="utf-8-sig")),record["main"],supp,bind_package=True)
    expected={"main.pdf"}; hashes={}
    refs=record.get("supplement_references",[])
    require(isinstance(refs,list),"supplement reference list")
    require(main.stat().st_size<=WORD_LIMIT,"main PDF exceeds checker safety cap")
    spans,page_text,fonts=examine_pdf(main.read_bytes(),policy,"main PDF",main=True)
    observed=sample_fonts(spans,policy,record.get("font_samples"),len(page_text))
    if supp is not None:
        z=artifact(root,supp,"supplement ZIP");require(z.parent==folder and z.name=="supplemental.zip","supplemental.zip must be beside main.pdf")
        expected.add("supplemental.zip");hashes=inspect_zip(z,policy)
        require(bool(refs),"supplement present but no main-paper references recorded")
        for ref in refs:
            fields(ref,("main_excerpt","member","supports"),"supplement reference")
            page=ref.get("page")
            require(type(page) is int and 1<=page<=len(page_text)
                    and norm(ref["main_excerpt"]) in page_text[page-1],"supplement reference absent from actual main text")
            require(ref["member"] in hashes,"referenced supplement member absent")
        coverage=record.get("planned_supplement_coverage")
        require(isinstance(coverage,dict) and set(coverage)==set(s.get("planned_items",{})),
                "supplement plan coverage missing or changed")
        for item,entry in coverage.items():
            fields(entry,("member","details"),"planned supplemental item")
            require(entry["member"] in hashes,"planned supplemental member absent")
    else:require(not refs and not record.get("planned_supplement_coverage"),"supplement references or coverage without package")
    require({f.name for f in folder.iterdir()}==expected,"submission directory contains unexpected files")
    cert=record.get("external_certification")
    require(isinstance(cert,dict) and cert.get("status") in ("not_run","passed","failed"),"external certification status explicit")
    require(cert["status"]!="failed","external certification failed")
    if cert["status"]=="passed":
        external=artifact(root,cert.get("receipt"),"actual external certification receipt")
        require(external.parent!=folder and external!=pp,"distinct external certification receipt required")
    else:require(not policy["external_certification_required"] and nonempty(cert.get("notes")),"required external certification not run")
    value=digest(record)
    if approvals:
        review=record.get("review"); fields(review,("mode","reviewer","notes","reviewed_digest"),"independent package review")
        require(review["mode"] in ("independent_agent","human"),"independent submission review required")
        require(all(review.get(k) is True for k in CHECKS),"submission review incomplete or failed")
        receipt=artifact(root,review.get("receipt"),"independent review receipt")
        require(receipt.parent!=folder and receipt!=pp,"distinct review evidence must remain outside submission directory")
        require(review["reviewed_digest"]==value,"stale submission review")
    return {"digest":value,"font_samples":observed,"embedded_font_count":len(fonts),"zip_members":len(hashes),
            "external_certification":cert["status"]}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("policy","digest","check"))
    parser.add_argument("--root",required=True)
    parser.add_argument("--record")
    args=parser.parse_args()
    try:
        root=Path(args.root).absolute();require(root.is_dir() and not root.is_symlink(),"private root required")
        rel=safe_rel(args.record or ("venue_policy.json" if args.action=="policy" else "submission_preflight.json"))
        p=root.joinpath(*rel.parts);require(p.resolve().is_relative_to(root.resolve()) and not p.is_symlink(),"invalid record path")
        obj=json.loads(p.read_text(encoding="utf-8-sig"))
        if args.action=="policy":validate_policy(root,obj);print("Venue policy record consistent; independently verify official currency and template.")
        else:
            result=validate(root,obj,approvals=args.action=="check");print(json.dumps(result,indent=2))
            print("Record/file consistency only; not external venue certification, privacy or scientific approval.")
    except (OSError,ValueError,KeyError,TypeError,ImportError,zipfile.BadZipFile) as exc:
        parser.exit(1,f"error: {exc}\n")
if __name__=="__main__":main()
