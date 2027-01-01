#!/usr/bin/env python3
"""asc-teacher-helper · 功能 5：题目数据强度审计（只读爱思创 + 本地代码评测）。

目标：用题目在爱思创题库的历史提交（AC / WA 代表代码），对照本地重建的新数据与
爱思创公开接口可下载的原测试数据，判断：
  - 原数据是否偏弱（放过了错误 AC / AC 在新数据超时或 RE / 历史 WA 代码通过原数据）；
  - 新数据是否偏弱（历史错误代码通过新数据）；
  - 原数据是否与题面/validator 不符、输入违规或存在异常用例；
  - 哪些题目需要人工复核或补强数据。

本脚本只做只读请求与本地评测，不提交代码、不修改爱思创/OJ 数据。
所有爱思创请求走 scripts/asc_api.py 的 AscClient（统一节流与鉴权）；首次使用先运行
`python scripts/asc_api.py login`。

阶段（可单独运行也可 all）：
  map      题号 -> 爱思创 questionId（缓存 cache/map.json）
  fetch    抓取分层提交、选 AC/WA 代表代码、检查原数据 DTO（cache/submissions）
  orig     下载公开可下载的原测试数据 zip（asc_original/<code>）
  eval     用代表代码在本地新数据/原数据上评测（eval/<code>.json）
  triage   AC故障/Wrong通过新数据 的失败点校验与分类（triage.tsv）
  orig-eval 用本地 std/validator 复核原测试数据（orig_eval_summary.json）
  report   汇总 summary.tsv / findings.md / findings_detail.tsv

典型用法：
  python scripts/audit_strength.py all --course 算法八 \
      --backup-root "/path/to/0x1800_OJ备份" --dmh ../DataMakerHelper

结果目录：
  <audit-work>/              缓存与运行目录（默认 <dmh>/.work/asc-audit-<course>，
                             不要把原测试数据/提交代码放进同步盘）
  <backup-root>/_审计/<course>/   报告目录
"""
from __future__ import annotations

import argparse
import csv
import difflib
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
import urllib.request
import warnings
import zipfile
from pathlib import Path

warnings.filterwarnings("ignore")

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import asc_api  # noqa: E402

BACKUP: Path | None = None
COURSE: str = ""
AUDIT: Path | None = None
REPORT: Path | None = None
DMH: Path | None = None
DM: Path | None = None
CLIENT: asc_api.AscClient | None = None
CANDIDATES: int = 8


# ---------------------------------------------------------------- 路径 / 通用

def resolve_dmh(explicit: str | None = None) -> Path | None:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("DATAMAKER_HOME")
    if env:
        return Path(env).expanduser().resolve()
    sibling = Path(__file__).resolve().parents[2] / "DataMakerHelper"
    if sibling.is_dir():
        return sibling
    return None


def default_work_dir(course: str, dmh: Path | None) -> Path:
    slug = re.sub(r"[^\w.-]+", "_", course, flags=re.UNICODE) or "course"
    if os.environ.get("AUDIT_WORK_DIR"):
        return Path(os.environ["AUDIT_WORK_DIR"]).expanduser().resolve()
    if dmh is not None:
        return (dmh / ".work" / f"asc-audit-{slug}").resolve()
    return (Path.home() / ".config" / "asc-helper" / "audit" / slug).resolve()


def save_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def load_json(p: Path, default=None):
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return default


def read_manifest_rows(course_root: Path) -> list[dict]:
    with open(course_root / "_清单.tsv", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def manifest_rows() -> list[dict]:
    rows = read_manifest_rows(BACKUP / COURSE)
    out = []
    for r in rows:
        if str(r.get("category") or "") in ("官方真题", "外部真题"):
            continue
        if str(r.get("status") or "ok") != "ok":
            continue
        out.append(r)
    return out


def manifest_titles() -> dict[str, str]:
    rows = read_manifest_rows(BACKUP / COURSE)
    return {str(r.get("code") or ""): str(r.get("list_title") or r.get("title") or "") for r in rows}


def get_client() -> asc_api.AscClient:
    global CLIENT
    if CLIENT is None:
        CLIENT = asc_api.AscClient(throttle=0.18)
    return CLIENT


# ---------------------------------------------------------------- map

def phase_map(args) -> None:
    client = get_client()
    cache_p = AUDIT / "cache" / "map.json"
    cache = load_json(cache_p, {})
    titles = manifest_titles()
    rows = manifest_rows()
    if args.codes:
        rows = [r for r in rows if r["code"] in set(args.codes)]
    for r in rows:
        code = r["code"]
        if code in cache and cache[code].get("questionId") and not args.force:
            continue
        found = None
        for q in (code, r.get("list_title") or "", r.get("title") or ""):
            if not q:
                continue
            try:
                d = client.question_page(q, page=1, page_size=20)
            except Exception as e:  # noqa: BLE001
                print(code, "query error", e, flush=True)
                continue
            recs = d.get("records") or d.get("list") or []
            hits = [x for x in recs if str(x.get("displayId")) == code]
            if len(hits) == 1:
                found = hits[0]
                break
        if not found:
            cache[code] = {"error": "not_found"}
            print(code, "not_found", flush=True)
        else:
            cache[code] = {"questionId": found["id"], "displayId": found.get("displayId"),
                           "title": found.get("title")}
            print(code, "qid", found["id"], found.get("title"), flush=True)
        save_json(cache_p, cache)
    print("mapped", len(cache), flush=True)


# ---------------------------------------------------------------- fetch

def norm_code(s: str) -> str:
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
    s = re.sub(r"//[^\n]*", "", s)
    s = re.sub(r"#include[^\n]*", "", s)
    s = re.sub(r"#define[^\n]*", "", s)
    s = re.sub(r"\s+", "", s)
    return s


def cluster_pick(items, n=8, code_key="code"):
    clusters = []
    for it in sorted(items, key=lambda x: -len(x.get(code_key) or "")):
        norm = norm_code(it.get(code_key) or "")
        placed = False
        for cl in clusters:
            sim = difflib.SequenceMatcher(None, norm, cl["norm"]).quick_ratio()
            if sim >= 0.82:
                cl["items"].append(it)
                placed = True
                break
        if not placed:
            clusters.append({"norm": norm, "items": [it]})
    reps = []
    for cl in clusters:
        its = sorted(cl["items"], key=lambda x: -len(x.get(code_key) or ""))
        reps.append(its[0])
    reps = reps[:n]
    if items:
        shortest = min(items, key=lambda x: len(x.get(code_key) or ""))
        if all(x.get("subId") != shortest.get("subId") for x in reps):
            reps.append(shortest)
    return reps[:n + 2]


def pick_candidates(rows, k=16):
    per = {}
    cand = []
    for r in sorted(rows, key=lambda x: x.get("subTime") or ""):
        u = r.get("userId")
        if per.get(u, 0) >= 2:
            continue
        per[u] = per.get(u, 0) + 1
        cand.append(r)
    if len(cand) > k:
        step = len(cand) / k
        cand = [cand[int(i * step)] for i in range(k)]
    return cand


def phase_fetch(args) -> None:
    client = get_client()
    mp = load_json(AUDIT / "cache" / "map.json", {})
    rows = manifest_rows()
    if args.codes:
        rows = [r for r in rows if r["code"] in set(args.codes)]
    n_cand = int(getattr(args, "candidates", None) or CANDIDATES)
    for r in rows:
        code = r["code"]
        m = mp.get(code) or {}
        qid = m.get("questionId")
        sp = AUDIT / "cache" / "submissions" / f"{code}.json"
        if sp.is_file() and not args.force:
            print(code, "cached", flush=True)
            continue
        if not qid:
            save_json(sp, {"code": code, "error": "no_qid"})
            continue
        try:
            first = client.question_submissions_page(qid, page=1, page_size=100)
        except Exception as e:  # noqa: BLE001
            save_json(sp, {"code": code, "error": str(e)[:200]})
            print(code, "subfail", e, flush=True)
            continue
        recs = first.get("data") or []
        total = first.get("total") or 0
        pages = max(1, (total + 99) // 100)
        allrows = list(recs)
        page_list = sorted(set([p for p in [2, 3, (pages + 1) // 2, pages] if 1 < p <= pages]))
        for p in page_list:
            try:
                d = client.question_submissions_page(qid, page=p, page_size=100)
                allrows += d.get("data") or []
            except Exception as e:  # noqa: BLE001
                print(code, "page fail", p, e, flush=True)
        byid = {x["id"]: x for x in allrows}
        allrows = list(byid.values())
        ac_rows = [x for x in allrows if x.get("subIsPass") == 1]
        wa_rows = [x for x in allrows if x.get("subIsPass") == 0]
        ce_rows = [x for x in allrows if x.get("subIsPass") == -1]
        picks = {"ac": pick_candidates(ac_rows, n_cand), "wrong": pick_candidates(wa_rows, n_cand)}
        out = {"code": code, "questionId": qid, "total": total, "pages": pages,
               "page_counts": {"all": len(allrows), "ac": len(ac_rows), "wrong": len(wa_rows),
                               "ce": len(ce_rows)},
               "ac": [], "wrong": []}
        for kind in ("ac", "wrong"):
            for row in picks[kind]:
                try:
                    det = client.submission_detail(row["id"])
                except Exception:  # noqa: BLE001
                    continue
                code_src = det.get("subCode") or ""
                st = det.get("subStatic") or ""
                if not code_src:
                    continue
                if kind == "wrong" and (st in ("AC", "CE") or ("CE" in st.upper() and kind == "wrong")):
                    continue
                out[kind].append({
                    "subId": row["id"], "uid": row.get("userId"), "time": row.get("subTime"),
                    "status": st or ("AC" if kind == "ac" else "WRONG"),
                    "lang": det.get("codeLanguage") or "", "code": code_src,
                })
        out["ac_reps"] = cluster_pick(out["ac"], 8)
        out["wrong_reps"] = cluster_pick(out["wrong"], 8)
        save_json(sp, out)
        print(code, "qid", qid, "total", total, "sampled", len(allrows),
              "ac_cand", len(out["ac"]), "wrong_cand", len(out["wrong"]),
              "reps", len(out["ac_reps"]), len(out["wrong_reps"]), flush=True)

    dto_cache = AUDIT / "cache" / "dto.json"
    dtos = load_json(dto_cache, {})
    for r in rows:
        code = r["code"]
        qid = (mp.get(code) or {}).get("questionId")
        if code in dtos and not args.force:
            continue
        if not qid:
            continue
        try:
            dto = client.get_problem_oj_dto(qid)
            tc = dto.get("testCase") if isinstance(dto, dict) else None
            dtos[code] = {"questionId": qid, "testCase": tc}
        except Exception as e:  # noqa: BLE001
            dtos[code] = {"questionId": qid, "error": str(e)[:200]}
        save_json(dto_cache, dtos)
    print("dto cached", len(dtos), flush=True)


# ---------------------------------------------------------------- orig

def safe_zip_extract(zf: zipfile.ZipFile, outdir: Path) -> list[str]:
    names = []
    outroot = outdir.resolve()
    for n in zf.namelist():
        if n.endswith("/"):
            continue
        target = (outdir / n).resolve()
        if outroot not in target.parents and target != outroot:
            raise RuntimeError(f"非法 zip 条目：{n}")
        data = zf.read(n)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        names.append(n)
    return names


def phase_orig(args) -> None:
    client = get_client()
    rows = manifest_rows()
    if args.codes:
        rows = [r for r in rows if r["code"] in set(args.codes)]
    dtos = load_json(AUDIT / "cache" / "dto.json", {})
    for r in rows:
        code = r["code"]
        info = dtos.get(code) or {}
        url = info.get("testCase")
        if not url:
            continue
        outdir = AUDIT / "asc_original" / code
        if (outdir / "orig_meta.json").is_file() and not args.force:
            continue
        outdir.mkdir(parents=True, exist_ok=True)
        try:
            client._polite()
            req = urllib.request.Request(url, headers={"User-Agent": asc_api.UA})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read(100 * 1024 * 1024 + 1)
                status = getattr(resp, "status", 200)
            if len(data) > 100 * 1024 * 1024 or status != 200:
                save_json(outdir / "orig_meta.json",
                          {"url": url, "status": status, "error": "bad response"})
                continue
            (outdir / "data.zip").write_bytes(data)
            tests = []
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = safe_zip_extract(zf, outdir)
                ins = [n for n in names if n.lower().endswith(".in")]
                for inp_name in sorted(ins):
                    base = inp_name[:-3]
                    ans_name = None
                    for ext in (".out", ".ans"):
                        cand = base + ext
                        if cand in names:
                            ans_name = cand
                            break
                    if ans_name:
                        tests.append({"name": Path(inp_name).stem, "in": inp_name, "ans": ans_name})
            save_json(outdir / "orig_meta.json", {
                "url": url, "status": 200, "bytes": len(data), "zip_files": len(names),
                "tests": len(tests), "test_pairs": tests})
            print(code, "orig tests", len(tests), "bytes", len(data), flush=True)
        except Exception as e:  # noqa: BLE001
            save_json(outdir / "orig_meta.json", {"url": url, "error": str(e)[:200]})
            print(code, "orig fail", e, flush=True)


# ---------------------------------------------------------------- eval

def ensure_dm() -> None:
    global DM
    if DMH is None or not (DMH / "backend" / "core" / "compiler.py").is_file():
        raise SystemExit("需要 DataMakerHelper（--dmh 或 DATAMAKER_HOME，或与 ascHelper 同级的 ../DataMakerHelper）")
    if str(DMH) not in sys.path:
        sys.path.insert(0, str(DMH))
    DM = DMH / "data" / "problems"


def load_tests(problem_dir: Path):
    t = problem_dir / "tests"
    ta = problem_dir / "tests-archive"
    tests = []
    if t.is_dir() and any(t.glob("*.in")):
        for f in sorted(t.glob("*.in"), key=lambda p: (len(p.stem), p.stem)):
            a = f.with_suffix(".ans")
            if a.is_file():
                tests.append((f.stem, f.read_bytes(), a.read_bytes()))
    elif ta.is_dir():
        for f in sorted(ta.glob("*.in.gz"), key=lambda p: (len(p.name), p.name)):
            a = ta / (f.name[:-6] + ".ans.gz")
            if a.is_file():
                tests.append((f.name[:-6], gzip.decompress(f.read_bytes()),
                              gzip.decompress(a.read_bytes())))
    return tests


def load_orig_tests(code: str):
    d = AUDIT / "asc_original" / code
    meta = load_json(d / "orig_meta.json", {})
    out = []
    for t in (meta.get("test_pairs") or meta.get("tests") or []):
        if not isinstance(t, dict):
            continue
        try:
            inp = (d / t["in"]).read_bytes()
            ans = (d / t["ans"]).read_bytes()
            out.append((t["name"], inp, ans))
        except Exception:  # noqa: BLE001
            pass
    return out


def compile_code(code: str, workdir: Path, lang: str):
    from backend.core import compiler
    workdir.mkdir(parents=True, exist_ok=True)
    if "Python" in lang:
        return ("python", None, "")
    if not ("C++" in lang or lang in ("C", "GCC", "Clang")):
        return ("skip", None, "unsupported_lang:" + lang)
    src = workdir / "main.cpp"
    exe = workdir / "a.out"
    src.write_text(code, encoding="utf-8")
    ok, msg = compiler.compile_cpp(src, exe)
    return ("cpp", (exe if ok else None), "" if ok else msg[:200])


def run_code(kind, exe, code, tests, tl_ms, ml_mb, workdir: Path):
    from backend.core import runner
    from backend.core.compare import compare_outputs
    workdir.mkdir(parents=True, exist_ok=True)
    if not tests:
        return {"verdict": "NO_TESTS", "case": None}
    for name, inp, ans in tests:
        ifp = workdir / "in.txt"
        ofp = workdir / "out.txt"
        ifp.write_bytes(inp)
        argv = ["/usr/bin/python3", "-c", code] if kind == "python" else [str(exe)]
        try:
            r = runner.run_process(argv, cwd=str(workdir), stdin_path=str(ifp),
                                   stdout_path=str(ofp),
                                   timeout_s=max(2.0, tl_ms / 1000.0 * 3.0),
                                   mem_limit_mb=max(64, int(ml_mb or 256)),
                                   cpu_limit_s=max(0.5, tl_ms / 1000.0 * 1.5))
        except Exception as e:  # noqa: BLE001
            return {"verdict": "RUNERR:" + str(e)[:80], "case": name}
        if r.timed_out or r.cpu_limit_hit:
            return {"verdict": "TLE", "case": name}
        if r.code not in (0, None):
            return {"verdict": "RE", "case": name, "code": r.code,
                    "stderr": (r.stderr or "")[:120]}
        got = ofp.read_text(encoding="utf-8", errors="replace") if ofp.is_file() else ""
        exp = ans.decode("utf-8", errors="replace")
        if not compare_outputs(exp, got):
            return {"verdict": "WA", "case": name}
    return {"verdict": "AC", "case": None}


def phase_eval(args) -> None:
    ensure_dm()
    rows = manifest_rows()
    if args.codes:
        rows = [r for r in rows if r["code"] in set(args.codes)]
    for r in rows:
        code = r["code"]
        out_p = AUDIT / "eval" / f"{code}.json"
        if out_p.is_file() and not args.force:
            continue
        meta = load_json(BACKUP / COURSE / "题目" / code / "meta.json", {})
        cfg = meta.get("config") or {}
        tl = int(cfg.get("timeMin") or cfg.get("timeMax") or 1000)
        ml = int(cfg.get("memoryMin") or 256)
        new_tests = load_tests(DM / code)
        orig_tests = load_orig_tests(code) if args.orig else []
        sub = load_json(AUDIT / "cache" / "submissions" / f"{code}.json", {}) or {}
        res = {"code": code, "title": r.get("title"), "new_tests": len(new_tests),
               "orig_tests": len(orig_tests), "tl": tl, "ml": ml, "ac": [], "wrong": []}
        for kind, key in (("ac", "ac_reps"), ("wrong", "wrong_reps")):
            reps = sub.get(key) or []
            for i, it in enumerate(reps, 1):
                src = it.get("code") or ""
                wd = AUDIT / "run" / code / f"{kind}{i}"
                k, exe, msg = compile_code(src, wd, it.get("lang") or "")
                row = {"subId": it.get("subId"), "uid": it.get("uid"), "lang": it.get("lang"),
                       "status": it.get("status"),
                       "compile": k if k != "cpp" else ("OK" if exe else "CE:" + msg)}
                if k == "cpp" and exe is None:
                    row["new"] = {"verdict": "CE", "case": None}
                elif k == "cpp" and exe:
                    row["new"] = run_code("cpp", exe, src, new_tests, tl, ml, wd / "new")
                    if orig_tests:
                        row["orig"] = run_code("cpp", exe, src, orig_tests, tl, ml, wd / "orig")
                elif k == "python":
                    row["new"] = run_code("python", None, src, new_tests, tl, ml, wd / "new")
                    if orig_tests:
                        row["orig"] = run_code("python", None, src, orig_tests, tl, ml, wd / "orig")
                else:
                    row["new"] = {"verdict": "SKIP_LANG", "case": None}
                res[kind].append(row)
                print(code, kind, i, row.get("status"), row.get("new", {}).get("verdict"),
                      row.get("orig", {}).get("verdict"), flush=True)
        save_json(out_p, res)


# ---------------------------------------------------------------- report

def phase_report(args) -> None:
    rows = manifest_rows()
    out_rows = []
    findings = []
    for r in rows:
        code = r["code"]
        ev = load_json(AUDIT / "eval" / f"{code}.json", {}) or {}
        sub = load_json(AUDIT / "cache" / "submissions" / f"{code}.json", {}) or {}
        new_n = ev.get("new_tests") or 0
        orig_n = ev.get("orig_tests") or 0

        def cnt(rows_, key, verdict="AC"):
            return sum(1 for x in rows_ if (x.get(key) or {}).get("verdict") == verdict)

        ac = ev.get("ac") or []
        wrong = ev.get("wrong") or []
        ac_new_ok = cnt(ac, "new")
        ac_new_n = len(ac)
        ac_orig_ok = cnt(ac, "orig")
        ac_orig_n = len([x for x in ac if x.get("orig")])
        wr_new_killed = len([x for x in wrong
                             if (x.get("new") or {}).get("verdict") not in ("AC", None)])
        wr_new_n = len(wrong)
        wr_orig_killed = len([x for x in wrong if x.get("orig") and
                              (x.get("orig") or {}).get("verdict") not in ("AC", None)])
        flags = []
        if any(x.get("status") == "AC" and (x.get("new") or {}).get("verdict")
               not in ("AC", "SKIP_LANG") for x in ac):
            bad = [x for x in ac if x.get("status") == "AC" and
                   (x.get("new") or {}).get("verdict") not in ("AC", "SKIP_LANG")]
            if bad:
                flags.append("AC_FAILS_NEW")
        if wrong and wr_new_killed == wr_new_n and wr_new_n > 0:
            flags.append("WRONG_ALL_KILLED")
        elif wrong and wr_new_killed < wr_new_n:
            flags.append("WRONG_PASSES_NEW")
        if orig_n:
            if any(x.get("orig") and (x.get("orig") or {}).get("verdict")
                   not in ("AC", "SKIP_LANG") for x in ac if x.get("status") == "AC"):
                flags.append("AC_FAILS_ORIG")
            if any(x.get("orig") and (x.get("orig") or {}).get("verdict") == "AC"
                   for x in wrong):
                flags.append("WRONG_PASSES_ORIG")
        if not ac and not wrong:
            flags.append("NO_SAMPLE")
        out_rows.append({
            "code": code, "title": r.get("title"), "total_sub": sub.get("total"),
            "ac_candidates": len(sub.get("ac") or []),
            "wrong_candidates": len(sub.get("wrong") or []),
            "ac_reps": ac_new_n, "wrong_reps": wr_new_n, "new_tests": new_n,
            "ac_new_ok": ac_new_ok, "ac_new_n": ac_new_n,
            "wrong_killed_new": wr_new_killed, "wrong_new_n": wr_new_n,
            "orig_tests": orig_n, "orig_data": "yes" if orig_n else "no",
            "ac_orig_ok": ac_orig_ok, "ac_orig_n": ac_orig_n,
            "wrong_killed_orig": wr_orig_killed, "flags": ",".join(flags) or "OK",
        })
        if flags and flags != ["OK"] and flags != ["WRONG_ALL_KILLED", "OK"]:
            for x in ac:
                if x.get("status") == "AC" and (x.get("new") or {}).get("verdict") \
                        not in ("AC", "SKIP_LANG"):
                    findings.append((code, "AC_FAILS_NEW", x.get("subId"), x.get("lang"),
                                     (x.get("new") or {}).get("verdict"),
                                     (x.get("new") or {}).get("case")))
            for x in wrong:
                if (x.get("new") or {}).get("verdict") == "AC":
                    findings.append((code, "WRONG_PASSES_NEW", x.get("subId"),
                                     x.get("lang"), "AC", None))
    cols = list(out_rows[0].keys()) if out_rows else ["code"]
    csv_p = REPORT / "summary.tsv"
    with open(csv_p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter="\t")
        w.writeheader()
        w.writerows(out_rows)
    lines = [f"# {COURSE} 自制题爱思创数据强度审计", "",
             f"审计题数：{len(out_rows)}", "",
             "| 题号 | 标题 | 提交总数 | AC代表 | 错误代表 | 新测试点 | AC通过新数据 | 错误击杀新数据 | 原数据 | AC通过原数据 | 结论 |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |"]
    for x in out_rows:
        lines.append(
            f"| {x['code']} | {x['title']} | {x['total_sub']} | {x['ac_new_n']} | "
            f"{x['wrong_new_n']} | {x['new_tests']} | {x['ac_new_ok']}/{x['ac_new_n']} | "
            f"{x['wrong_killed_new']}/{x['wrong_new_n']} | {x['orig_data']} | "
            f"{x['ac_orig_ok']}/{x['ac_orig_n']} | {x['flags']} |")
    (REPORT / "findings.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with open(REPORT / "findings_detail.tsv", "w", encoding="utf-8") as f:
        f.write("code\tkind\tsubId\tlang\tverdict\tcase\n")
        for x in findings:
            f.write("\t".join(str(v) for v in x) + "\n")
    print("report", csv_p, "rows", len(out_rows), "findings", len(findings), flush=True)


# ---------------------------------------------------------------- triage

def _compile_cached(src: Path, out: Path, with_testlib: bool = False):
    from backend.core import compiler
    if out.is_file() and out.stat().st_mtime >= src.stat().st_mtime:
        return True, ""
    return compiler.compile_cpp(src, out, with_testlib=with_testlib)


def phase_triage(args) -> None:
    ensure_dm()
    from backend.core import runner
    from backend.core.compare import compare_outputs
    rows = list(csv.DictReader(open(REPORT / "summary.tsv", encoding="utf-8"), delimiter="\t"))
    details = []
    for r in rows:
        code = r["code"]
        flags = r["flags"].split(",")
        if not ("AC_FAILS_NEW" in flags or "WRONG_PASSES_NEW" in flags):
            continue
        ev = json.load(open(AUDIT / "eval" / f"{code}.json", encoding="utf-8"))
        tests = load_tests(DM / code)
        tmap = {name: (inp, ans) for name, inp, ans in tests}
        wd = AUDIT / "triage" / code
        wd.mkdir(parents=True, exist_ok=True)
        val_bin = wd / "validator"
        std_bin = wd / "std"
        brute_bin = wd / "brute"
        cok, _ = _compile_cached(DM / code / "validator.cpp", val_bin, True)
        _compile_cached(DM / code / "std.cpp", std_bin)
        _compile_cached(DM / code / "brute.cpp", brute_bin)
        for x in ev.get("ac") or []:
            newv = (x.get("new") or {}).get("verdict")
            if newv in ("AC", None, "SKIP_LANG") or "CE:" in str(x.get("compile")):
                continue
            case = (x.get("new") or {}).get("case")
            if case not in tmap:
                continue
            inp, ans = tmap[case]
            inp_p = wd / f"case_{case}.in"
            inp_p.write_bytes(inp)
            vres = runner.run_process([str(val_bin.resolve())], cwd=str(wd), stdin_path=str(inp_p),
                                      timeout_s=6) if cok else None
            valid = bool(vres and vres.ok and not vres.timed_out)

            def run_bin(binp, name):
                if not binp.is_file():
                    return None
                op = wd / f"{name}.out"
                rr = runner.run_process([str(binp.resolve())], cwd=str(wd), stdin_path=str(inp_p),
                                        stdout_path=str(op), timeout_s=6)
                if not rr.ok:
                    return {"ok": False, "verdict": "TLE" if rr.timed_out else "RE",
                            "timed_out": bool(rr.timed_out)}
                txt = op.read_text(errors="replace") if op.is_file() else ""
                return {"ok": compare_outputs(ans.decode(errors="replace"), txt), "out": txt[:300],
                        "timed_out": bool(rr.timed_out)}

            sout = run_bin(std_bin, "std")
            bout = run_bin(brute_bin, "brute")
            sb_same = bool(sout and sout.get("ok") and bout and
                           (bout.get("ok") or bout.get("timed_out")))
            local_ans_full = ans.decode(errors="replace")
            ac_match = 0
            ac_total = 0
            ac_diff = []
            for j, y in enumerate(ev.get("ac") or [], 1):
                if (y.get("new") or {}).get("verdict") == "SKIP_LANG" or \
                        "CE:" in str(y.get("compile")):
                    continue
                ac_total += 1
                binp = AUDIT / "run" / code / f"ac{j}" / "a.out"
                if not binp.is_file():
                    continue
                op = wd / f"ac{j}.out"
                rr = runner.run_process([str(binp.resolve())], cwd=str(wd), stdin_path=str(inp_p),
                                        stdout_path=str(op), timeout_s=6)
                if rr.ok and op.is_file() and compare_outputs(local_ans_full,
                                                               op.read_text(errors="replace")):
                    ac_match += 1
                else:
                    ac_diff.append(j)
            if newv in ("TLE", "RE") and ac_match == 0 and valid and (sout and sout.get("ok")) \
                    and (newv == "TLE" or len(inp) >= 10000):
                cls = "原数据偏弱_AC在新数据TLE/RE"
            elif newv in ("TLE", "RE") and ac_match == 0 and valid and (sout and sout.get("ok")):
                cls = "新数据/代码边界异常_需核对"
            elif newv == "TLE":
                cls = "原数据偏弱_AC在新数据超时" if valid else "新数据输入非法_TLE"
            elif not valid:
                cls = "新数据输入非法/校验器边界不清"
            elif not (sout and sout.get("ok")):
                cls = "新数据标程异常_需核对"
            elif bout and not bout.get("ok") and not bout.get("timed_out"):
                cls = "新数据暴力异常_需核对"
            elif ac_total and ac_match == 0 and ac_total >= 3:
                cls = "历史AC全部不支持新答案_需人工核对新数据或题面边界"
            elif ac_match > 0:
                cls = "原数据偏弱_错误AC实现被原数据放过"
            else:
                cls = "样本不足_需人工核对"
            details.append({
                "code": code, "kind": "AC_FAILS_NEW", "subId": x.get("subId"),
                "asc_status": x.get("status"), "lang": x.get("lang"), "verdict": newv,
                "case": case, "validator_ok": valid, "std_ok": bool(sout and sout.get("ok")),
                "brute_ok": bool(bout and bout.get("ok")), "std_brute_same": sb_same,
                "local_ans": local_ans_full[:300].replace("\n", "\\n"),
                "ac_match_local": f"{ac_match}/{ac_total}", "classification": cls,
            })
        for x in ev.get("wrong") or []:
            if (x.get("new") or {}).get("verdict") == "AC":
                details.append({
                    "code": code, "kind": "WRONG_PASSES_NEW", "subId": x.get("subId"),
                    "asc_status": x.get("status"), "lang": x.get("lang"), "verdict": "AC",
                    "case": None, "validator_ok": None, "std_ok": None, "brute_ok": None,
                    "std_brute_same": None, "local_ans": "", "ac_match_local": "",
                    "classification": "新数据偏弱_原判错误代码通过新数据",
                })
    cols = ["code", "kind", "subId", "asc_status", "lang", "verdict", "case",
            "validator_ok", "std_ok", "brute_ok", "std_brute_same", "local_ans",
            "ac_match_local", "classification"]
    with open(REPORT / "triage.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter="\t")
        w.writeheader()
        w.writerows(details)
    print("triage rows", len(details), flush=True)
    from collections import Counter
    print(Counter(x["classification"] for x in details), flush=True)


# ---------------------------------------------------------------- orig-eval

def phase_orig_eval(args) -> None:
    ensure_dm()
    from backend.core import compiler, runner
    from backend.core.compare import compare_outputs
    res = {}
    for r in manifest_rows():
        code = r["code"]
        if args.codes and code not in set(args.codes):
            continue
        meta = load_json(AUDIT / "asc_original" / code / "orig_meta.json", {})
        pairs = meta.get("test_pairs") or []
        if not pairs:
            continue
        d = AUDIT / "asc_original" / code
        wd = AUDIT / "orig_eval" / code
        wd.mkdir(parents=True, exist_ok=True)
        okv, _ = compiler.compile_cpp(DM / code / "validator.cpp", wd / "validator",
                                      with_testlib=True)
        oks, _ = compiler.compile_cpp(DM / code / "std.cpp", wd / "std")
        v_ok = v_fail = s_ok = total = 0
        firstbad = ""
        for t in pairs:
            try:
                inp = (d / t["in"]).read_bytes()
                ans = (d / t["ans"]).read_bytes()
            except Exception:  # noqa: BLE001
                continue
            total += 1
            (wd / "in.txt").write_bytes(inp)
            if okv:
                rv = runner.run_process([str((wd / "validator").resolve())], cwd=str(wd),
                                        stdin_path=str(wd / "in.txt"), timeout_s=6)
                if rv.ok and not rv.timed_out:
                    v_ok += 1
                else:
                    v_fail += 1
                    if not firstbad:
                        firstbad = f"validator fail {t['name']}: {((rv.stderr or '')[:80]).replace(chr(10), ' ')}"
            if oks:
                ro = runner.run_process([str((wd / "std").resolve())], cwd=str(wd),
                                        stdin_path=str(wd / "in.txt"), stdout_path=str(wd / "out.txt"),
                                        timeout_s=6)
                got = (wd / "out.txt").read_text(errors="replace") if (wd / "out.txt").is_file() else ""
                if ro.ok and compare_outputs(ans.decode(errors="replace"), got):
                    s_ok += 1
                elif not firstbad:
                    firstbad = "std mismatch " + t["name"]
        res[code] = {"tests": total, "validator_pass": f"{v_ok}/{total}",
                     "std_match": f"{s_ok}/{total}", "firstbad": firstbad}
        print(code, res[code], flush=True)
    save_json(AUDIT / "orig_eval_summary.json", res)
    print("orig-eval codes", len(res), flush=True)


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    global BACKUP, COURSE, AUDIT, REPORT, DMH, DM, CANDIDATES
    ap = argparse.ArgumentParser(
        description="题目数据强度审计（只读爱思创 + 本地评测；当前会话模型负责最终判定与增强）")
    ap.add_argument("phase", choices=["map", "fetch", "orig", "eval", "triage",
                                      "orig-eval", "report", "all"])
    ap.add_argument("--course", required=True,
                    help="OJ 备份的课程/题单目录名（需含 _清单.tsv 与 题目/<code>/meta.json）")
    ap.add_argument("--backup-root", default=os.environ.get("OJ_BACKUP_ROOT") or ".",
                    help="OJ 备份根目录（默认 OJ_BACKUP_ROOT 或当前目录）")
    ap.add_argument("--dmh", default=None,
                    help="DataMakerHelper 路径（默认 DATAMAKER_HOME 或同级 ../DataMakerHelper）")
    ap.add_argument("--work-dir", default=None,
                    help="审计缓存/运行目录（默认 <dmh>/.work/asc-audit-<course>；不要放同步盘）")
    ap.add_argument("--report-dir", default=None,
                    help="报告目录（默认 <backup-root>/_审计/<course>）")
    ap.add_argument("--codes", nargs="*", help="只处理指定题号")
    ap.add_argument("--candidates", type=int,
                    default=int(os.environ.get("AUDIT_CANDIDATES", "8")),
                    help="每题抽取的 AC/WA 候选提交数（默认 8）")
    ap.add_argument("--force", action="store_true", help="忽略缓存重新执行")
    ap.add_argument("--orig", action="store_true", default=True,
                    help="eval 时同时评测可下载的原测试数据（默认开启）")
    args = ap.parse_args(argv)

    BACKUP = Path(args.backup_root).expanduser().resolve()
    COURSE = args.course
    if not (BACKUP / COURSE / "_清单.tsv").is_file():
        ap.error(f"找不到课程清单：{BACKUP / COURSE / '_清单.tsv'}")
    DMH = resolve_dmh(args.dmh)
    AUDIT = Path(args.work_dir).expanduser().resolve() if args.work_dir else default_work_dir(COURSE, DMH)
    REPORT = (Path(args.report_dir).expanduser().resolve() if args.report_dir
              else (BACKUP / "_审计" / COURSE))
    AUDIT.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(parents=True, exist_ok=True)
    CANDIDATES = args.candidates

    if args.phase in ("map", "all"):
        phase_map(args)
    if args.phase in ("fetch", "all"):
        phase_fetch(args)
    if args.phase in ("orig", "all"):
        phase_orig(args)
    if args.phase in ("eval", "all"):
        phase_eval(args)
    if args.phase in ("report", "all"):
        phase_report(args)
    if args.phase in ("triage", "all"):
        phase_triage(args)
    if args.phase in ("orig-eval", "all"):
        phase_orig_eval(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
