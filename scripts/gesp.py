#!/usr/bin/env python3
"""asc-teacher-helper · 功能 4：GESP 真题解析全流程。

阶段（可单独重跑，中间产物落本地任务目录）：
  download      官方真题 PDF 抓取：https://gesp.ccf.org.cn/101/1010/index.html
  ocr           PaddleOCR-VL（OpenAI 兼容接口）逐页解析 PDF → raw.md
  normalize     规整 OCR 原文为 GESP 卷面 Markdown（标准 v1.2 骨架）
  validate      卷面结构/题量/答案/解析/代码门禁
  typst         由卷面解析 Markdown 生成 analysis.typ 并调用 typst 导出 PDF
  data-prepare/check/package  编程题 DataMaker 测试数据与上传 zip
  site-check    检查爱思创题库是否已有对应编程题
  upload-problem（plan/apply）上传缺失编程题（题号由用户指定）
  upload-paper  （plan/apply）上传整套 GESP 试卷并回读核对

依赖：Python 标准库；PDF 转图片用 poppler 的 pdftoppm；Typst 用本机 typst；
DataMaker 由 scripts/gen_data.py 驱动（只在 data-* 阶段按需加载）。
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

OFFICIAL_INDEX = "https://gesp.ccf.org.cn/101/1010/index.html"
OFFICIAL_HOST = "gesp.ccf.org.cn"
DEFAULT_OCR_BASE = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
DEFAULT_OCR_MODEL = "PaddleOCR-VL-1.8"
OPENAI_OCR_BASE = "https://api.siliconflow.cn/v1"
OPENAI_OCR_MODEL = "PaddlePaddle/PaddleOCR-VL-1.5"
DEFAULT_APIKEY_DIR = Path.home() / ".config" / "asc-helper" / "keys"
GESP_CONFIG = Path.home() / ".config" / "asc-helper" / "gesp.json"

SECTION_SINGLE = "### 1 单选题（每题 2 分，共 30 分）"
SECTION_JUDGE = "### 2 判断题（每题 2 分，共 20 分）"
SECTION_CODE = "### 3 编程题（每题 25 分，共 50 分）"
SECTION_TITLES = {"single": SECTION_SINGLE, "judge": SECTION_JUDGE,
                  "code": SECTION_CODE}

_RE_Q_STEM = re.compile(r"^\*\*第\s*(\d+)\s*题\*\*\s*(.*)$")
_RE_OPTION = re.compile(r"^([A-D])\.\s+(.*)$")
_RE_IMAGE_LINE = re.compile(r"^\s*!\[[^\]]*\]\(\s*[^)\s]+\s*\)\s*$")
_RE_ANSWER_HEAD = re.compile(r"^>\s*\[!answer\]-\s*答案\s*$")
_RE_PROB_HEAD = re.compile(r"^####\s+(\d+(?:\.\d+)*)\s+编程题\s*(\d+)\s*(.*)$")
_RE_SUB_HEAD = re.compile(r"^#####\s+(?:([0-9][0-9.]*)\s+)?(.+?)\s*$")
_RE_SAMPLE_HEAD = re.compile(r"^######\s+(?:([0-9][0-9.]*)\s+)?(.+?)\s*$")
_RE_META = re.compile(r"^-\s*\*\*(.+?)\*\*[：:]\s*(.*)$")


def _read(path: str | Path) -> str:
    return Path(path).expanduser().read_text(encoding="utf-8")


def _write(path: str | Path, text: str) -> None:
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _json_out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _fetch_bytes(url: str, timeout: float = 60.0) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "Referer": "https://gesp.ccf.org.cn/",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _fetch_text(url: str, timeout: float = 60.0) -> str:
    return _fetch_bytes(url, timeout).decode("utf-8", "replace")


# ================================================================ 1. 官方真题下载

def parse_index(html_text: str) -> list[dict]:
    """官方真题索引页 → 文章列表（只收 /101/1010/ID.html）。"""
    out: list[dict] = []
    seen: set[str] = set()
    pat = re.compile(
        r'<a[^>]+href="(?:https?://gesp\.ccf\.org\.cn)?(/101/1010/(\d+)\.html)"[^>]*>'
        r'(.*?)</a>', re.S | re.I)
    for m in pat.finditer(html_text or ""):
        href, aid, inner = m.group(1), m.group(2), m.group(3)
        if aid in seen:
            continue
        text = re.sub(r"<[^>]+>", " ", inner)
        text = re.sub(r"\s+", " ", html.unescape(text)).strip()
        tm = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月", text)
        ym = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
        if not tm and ym:
            tm = ym
        if not tm:
            continue
        title = text
        # 索引页 anchor 里包含标题 + 日期 + 摘要，截到第一个日期之前
        title = re.split(r"\s+20\d\d-\d{1,2}-\d{1,2}", title)[0].strip()
        title = re.sub(r"\s*\d{4}\s*年.*$", "", title).strip() or title
        seen.add(aid)
        out.append({
            "article_id": aid,
            "url": "https://gesp.ccf.org.cn" + href,
            "title": title or f"GESP {tm.group(1)}年{tm.group(2)}月真题",
            "year": int(tm.group(1)), "month": int(tm.group(2)),
            "date": "-".join(ym.groups()) if ym else "",
        })
    return out


def parse_article_pdfs(html_text: str, page_url: str = "") -> list[dict]:
    """文章页 → PDF 附件清单 [{'url','title','year','month','language','level'}]。"""
    out: list[dict] = []
    seen: set[str] = set()
    pat = re.compile(r'<a[^>]+href="([^"]+\.pdf(?:\?[^"]*)?)"[^>]*>(.*?)</a>',
                     re.S | re.I)
    for m in pat.finditer(html_text or ""):
        href = urllib.parse.urljoin(page_url, m.group(1))
        if href in seen:
            continue
        text = html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            text = Path(urllib.parse.urlparse(href).path).name
        seen.add(href)
        yr = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", text)
        lang = ""
        for cand in ("C++", "Python", "图形化编程"):
            if cand.lower() in text.lower():
                lang = cand
                break
        lv = re.search(r"([1-8])\s*级", text)
        out.append({
            "url": href, "title": text,
            "year": int(yr.group(1)) if yr else None,
            "month": int(yr.group(2)) if yr else None,
            "language": lang,
            "level": int(lv.group(1)) if lv else None,
            "kind": "真题" if "真题" in text or "试题" in text else "资料",
        })
    return out


def cmd_download(args) -> int:
    url = args.index_url or OFFICIAL_INDEX
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host != OFFICIAL_HOST:
        raise SystemExit(f"只允许从官方域名 {OFFICIAL_HOST} 下载，拒绝：{url}")
    articles = parse_index(_fetch_text(url))
    if args.year:
        articles = [a for a in articles if a["year"] == int(args.year)]
    if args.month:
        articles = [a for a in articles if a["month"] == int(args.month)]
    if not articles:
        _json_out({"ok": False, "error": "索引里没有匹配的真题文章", "items": []})
        return 1
    records: list[dict] = []
    for art in articles:
        try:
            h = _fetch_text(art["url"])
        except Exception as e:  # noqa: BLE001
            print(f"[warn] 文章读取失败 {art['url']}: {e}", file=sys.stderr)
            continue
        for pdf in parse_article_pdfs(h, art["url"]):
            pdf.update({"article_id": art["article_id"], "article_title": art["title"],
                        "year": pdf["year"] or art["year"],
                        "month": pdf["month"] or art["month"]})
            if args.language and pdf["language"].lower() != args.language.lower():
                continue
            if args.level and pdf["level"] != int(args.level):
                continue
            records.append(pdf)
    if not records:
        _json_out({"ok": False, "error": "没有匹配的 PDF", "items": []})
        return 1
    out_dir = Path(args.out).expanduser() if args.out else None
    results = []
    for rec in records:
        base = Path(urllib.parse.urlparse(rec["url"]).path).name
        filename = (f"GESP{rec['level']}级_{rec['year']}.{rec['month']:02d}_"
                    f"{rec['language']}_{rec['article_id']}_{base}"
                    if rec.get("year") and rec.get("month") and rec.get("level")
                    else base)
        filename = re.sub(r"[\\/:*?\"<>|\s]+", "_", filename)
        item = {**rec, "filename": filename}
        if args.apply and out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)
            target = out_dir / filename
            if target.exists() and target.stat().st_size > 1000 and not args.force:
                item.update({"saved": str(target), "cached": True})
            else:
                data = _fetch_bytes(rec["url"], timeout=120)
                if not data.startswith(b"%PDF"):
                    print(f"[warn] 不是 PDF：{rec['url']}", file=sys.stderr)
                    continue
                target.write_bytes(data)
                item.update({"saved": str(target), "cached": False,
                             "bytes": len(data)})
        results.append(item)
    _json_out({"ok": True, "count": len(results), "items": results,
               "applied": bool(args.apply)})
    return 0


# ================================================================ 2. PaddleOCR-VL

def _load_gesp_config() -> dict:
    if GESP_CONFIG.is_file():
        try:
            return json.loads(GESP_CONFIG.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


def resolve_ocr_config(args) -> dict:
    """返回 {base_url, api_key, model, key_source}；永不打印 api_key。"""
    cfg = _load_gesp_config()
    base = (getattr(args, "ocr_base_url", None) or os.environ.get("GESP_OCR_BASE_URL")
            or cfg.get("ocr_base_url") or DEFAULT_OCR_BASE).rstrip("/")
    model = (getattr(args, "ocr_model", None) or os.environ.get("GESP_OCR_MODEL")
             or cfg.get("ocr_model") or DEFAULT_OCR_MODEL)
    key = os.environ.get("GESP_OCR_API_KEY") or cfg.get("ocr_api_key") or ""
    source = "env/config" if key else ""
    if not key:
        kf = (getattr(args, "ocr_key_file", None)
              or cfg.get("ocr_key_file") or "")
        cands: list[Path] = []
        if kf:
            cands.append(Path(kf).expanduser())
        else:
            api_dir = Path(os.environ.get("ASC_APIKEY_DIR") or
                           (getattr(args, "api_key_dir", None)
                            or cfg.get("api_key_dir") or DEFAULT_APIKEY_DIR))
            if api_dir.is_dir():
                if "aistudio-app.com" in base:
                    # 官方 PaddleOCR-VL Job API 使用飞桨/星河令牌（PP飞桨.txt）
                    cands.extend(sorted(api_dir.glob("PP*.txt")))
                    cands.extend(sorted(api_dir.glob("*paddle*.txt")))
                    cands.extend(sorted(api_dir.glob("*siliconflow*.txt")))
                else:
                    # OpenAI 兼容通道（如 SiliconFlow）
                    cands.extend(sorted(api_dir.glob("*siliconflow*.txt")))
                    cands.extend(sorted(api_dir.glob("PP*.txt")))
        for c in cands:
            if c.is_file():
                key = c.read_text(encoding="utf-8").strip()
                source = str(c)
                if "PP" in c.name:
                    # PP 文件若是非 OpenAI 形状的令牌，不硬猜服务地址；仍交给用户覆盖 base_url
                    pass
                break
    if not key:
        raise SystemExit("找不到 OCR API Key：请运行 `python scripts/gesp.py setup "
                         "--ocr-key-file <令牌文件路径>` 写入个人配置，或设置环境变量 "
                         "GESP_OCR_API_KEY；不要在对话/仓库中粘贴密钥。")
    return {"base_url": base, "api_key": key, "model": model,
            "key_source": source}


def _ocr_models(cfg: dict) -> list[str]:
    req = urllib.request.Request(cfg["base_url"] + "/models",
                                 headers={"Authorization": "Bearer " + cfg["api_key"]})
    try:
        data = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return []
    return [str(m.get("id")) for m in data.get("data") or [] if m.get("id")]


def resolve_ocr_model(cfg: dict, requested: str) -> tuple[str, str]:
    """模型不存在时自动选用服务端可用的最新 PaddleOCR-VL，并明确告警。"""
    if "aistudio-app.com" in cfg.get("base_url", ""):
        return requested, ""
    models = _ocr_models(cfg)
    if not models or requested in models:
        return requested, ""
    cand = [m for m in models if "PaddleOCR-VL" in m or "paddleocr-vl" in m.lower()]
    if not cand:
        return requested, ""
    cand.sort(key=lambda s: [int(x) for x in re.findall(r"\d+", s)])
    chosen = cand[-1]
    return chosen, f"请求模型 {requested} 不存在，服务端可用最新为 {chosen}；已按 {chosen} 执行"


def _pdf_to_images(pdf: Path, out_dir: Path, dpi: int = 160) -> list[Path]:
    if not shutil.which("pdftoppm"):
        raise SystemExit("找不到 pdftoppm（poppler-utils），无法把 PDF 渲染成页面图片")
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = out_dir / "page"
    subprocess.run(["pdftoppm", "-jpeg", "-r", str(dpi), str(pdf), str(prefix)],
                   check=True, capture_output=True, text=True)
    imgs = sorted(out_dir.glob("page-*.jpg"),
                  key=lambda p: int(re.findall(r"(\d+)", p.stem)[-1]))
    if not imgs:
        raise SystemExit(f"PDF 没有渲染出页面：{pdf}")
    return imgs


# PaddleOCR-VL 是专用 OCR 模型，官方原生提示词为 "OCR:"；
# 换成自定义长提示词在实测中会触发重复/臆造（2026-12-29 26.6 八级实测）。
_OCR_PAGE_PROMPT = "OCR:"


def clean_ocr_text(text: str) -> str:
    """清理 OCR 原生输出：定位标记、HTML 实体、代码块行号、页脚页码。"""
    import html as _html
    s = str(text or "")
    s = re.sub(r"<\|LOC_\d+\|>", " ", s)
    s = _html.unescape(s)
    lines = []
    for ln in s.splitlines():
        # 代码区逐行行号：连续出现 `数字 代码` 时去掉行号前缀
        m = re.match(r"^(\s*)(\d+)(\s+)(#include\b|using\s+namespace\b|"
                     r"(?:long\s+long|int|const\s+int|double|float|bool|char|"
                     r"struct|void|vector|string|return|if|for|while|switch|"
                     r"else|break|continue|[a-zA-Z_]\w*\s*(?:\(|=|\[|\.))[^\n]*)$", ln)
        if m and (len(m.group(2)) <= 3):
            indent = m.group(1)
            code = m.group(4)
            # 保留原缩进（OCR 行号后通常还有缩进，已被 m.group(3) 吞掉时补两格）
            lines.append(indent + "    " + code if code[:1] not in ("}", ")") else code)
        else:
            lines.append(ln.rstrip())
    s = "\n".join(lines)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s


def _ocr_page(cfg: dict, model: str, img: Path, timeout: float = 180.0) -> str:
    b64 = base64.b64encode(img.read_bytes()).decode("ascii")
    body = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": _OCR_PAGE_PROMPT},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}},
            ],
        }],
        "temperature": 0,
        "max_tokens": 8192,
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    last_err = None
    for attempt in range(3):
        req = urllib.request.Request(
            cfg["base_url"] + "/chat/completions", data=data, method="POST",
            headers={"Authorization": "Bearer " + cfg["api_key"],
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            msg = ((payload.get("choices") or [{}])[0].get("message") or {})
            content = msg.get("content") or ""
            if isinstance(content, list):
                content = "".join(x.get("text", "") for x in content
                                  if isinstance(x, dict))
            if not str(content).strip():
                raise RuntimeError("OCR 返回空内容")
            return clean_ocr_text(str(content))
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise SystemExit(f"OCR 请求失败（{img.name}）：{last_err}")


def _paddleocr_submit_job(cfg: dict, pdf: Path, payload_opt: dict) -> str:
    boundary = "----PaddleOCRVL" + os.urandom(12).hex()
    parts: list[bytes] = []
    for k, v in (("model", cfg["model"]),
                 ("optionalPayload", json.dumps(payload_opt))):
        parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\""
                      f"\r\n\r\n{v}\r\n").encode("utf-8"))
    parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                  f"filename=\"{pdf.name}\"\r\nContent-Type: application/pdf\r\n\r\n"
                  ).encode("utf-8"))
    parts.append(pdf.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode("ascii"))
    body = b"".join(parts)
    req = urllib.request.Request(
        cfg["base_url"], data=body, method="POST",
        headers={"Authorization": f"bearer {cfg['api_key']}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace") if e.fp else ""
        raise SystemExit(f"PaddleOCR-VL 提交任务失败 HTTP {e.code}：{text[:500]}")
    except urllib.error.URLError as e:
        raise SystemExit(f"PaddleOCR-VL 网络错误：{e.reason}")
    jid = ((data.get("data") or {}).get("jobId")
           if isinstance(data, dict) else None)
    if not jid:
        raise SystemExit(f"PaddleOCR-VL 未返回 jobId：{str(data)[:500]}")
    return str(jid)


def _paddleocr_poll_job(cfg: dict, job_id: str, *, timeout: float,
                        interval: float) -> dict:
    url = cfg["base_url"].rstrip("/") + "/" + job_id
    deadline = time.monotonic() + float(timeout)
    last_state = None
    while True:
        req = urllib.request.Request(
            url, headers={"Authorization": f"bearer {cfg['api_key']}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace") if e.fp else ""
            raise SystemExit(f"PaddleOCR-VL 查询任务失败 HTTP {e.code}：{text[:500]}")
        except urllib.error.URLError as e:
            raise SystemExit(f"PaddleOCR-VL 查询网络错误：{e.reason}")
        data = payload.get("data") or {}
        state = str(data.get("state") or "").lower()
        prog = data.get("extractProgress") or {}
        if state != last_state:
            print(f"  job {job_id} state={state} pages="
                  f"{prog.get('extractedPages', '?')}/{prog.get('totalPages', '?')}",
                  file=sys.stderr)
            last_state = state
        if state == "done":
            return data
        if state == "failed":
            raise SystemExit("PaddleOCR-VL 任务失败：" + str(data.get("errorMsg") or "未知错误"))
        if time.monotonic() > deadline:
            raise SystemExit(f"PaddleOCR-VL 任务轮询超时（{timeout}s），jobId={job_id}；"
                             "可稍后用 --resume-job 继续查询")
        time.sleep(max(0.2, float(interval)))


def _download_paddleocr_results(jsonl_url: str, out_dir: Path) -> tuple[list[str], list[Path]]:
    with urllib.request.urlopen(jsonl_url, timeout=180) as resp:
        raw = resp.read().decode("utf-8", "replace")
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    texts: list[str] = []
    saved_images: list[Path] = []
    page_num = 0
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            result = json.loads(line).get("result") or {}
        except ValueError:
            continue
        for res in result.get("layoutParsingResults") or []:
            md_text = ((res.get("markdown") or {}).get("text") or "")
            md_text = clean_ocr_text(md_text)
            _write(pages_dir / f"page-{page_num + 1:02d}.md", md_text + "\n")
            texts.append(md_text)
            # 下载 Markdown 中引用的图片（保持相对路径）
            for img_path, img_url in (((res.get("markdown") or {}).get("images") or {})).items():
                try:
                    img_bytes = _fetch_bytes(img_url, timeout=60)
                    target = out_dir / img_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(img_bytes)
                    saved_images.append(target)
                except Exception as e:  # noqa: BLE001
                    print(f"[warn] 图片下载失败 {img_path}: {e}", file=sys.stderr)
            for img_name, img_url in (res.get("outputImages") or {}).items():
                try:
                    img_bytes = _fetch_bytes(img_url, timeout=60)
                    target = out_dir / "output_images" / f"{img_name}_{page_num + 1}.jpg"
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(img_bytes)
                    saved_images.append(target)
                except Exception:  # noqa: BLE001
                    pass
            page_num += 1
    if not texts:
        raise SystemExit("PaddleOCR-VL 结果中没有解析到页面 Markdown")
    return texts, saved_images


def cmd_ocr(args) -> int:
    pdf = Path(args.pdf).expanduser()
    if not pdf.is_file():
        raise SystemExit(f"PDF 不存在：{pdf}")
    out_dir = Path(args.out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = resolve_ocr_config(args)
    backend = getattr(args, "ocr_backend", "auto") or "auto"
    use_official = ("aistudio-app.com" in cfg["base_url"]
                    if backend == "auto" else backend == "paddleocr")
    model, warning = resolve_ocr_model(cfg, cfg["model"])
    if warning:
        print("[warn] " + warning, file=sys.stderr)
    pages_dir = out_dir / "pages"
    cached_pages = sorted(pages_dir.glob("page-*.md")) if pages_dir.is_dir() else []
    manifest = []
    if cached_pages and not args.force:
        texts = [clean_ocr_text(p.read_text(encoding="utf-8")) for p in cached_pages]
        limit = len(texts) if not args.pages else min(len(texts), int(args.pages))
        texts = texts[:limit]
        for i, t in enumerate(texts, 1):
            manifest.append({"page": i, "file": str(pages_dir / f"page-{i:02d}.md"),
                             "cached": True, "chars": len(t)})
    elif use_official:
        job_meta_path = out_dir / "job.json"
        job_id = None
        if args.resume_job:
            job_id = args.resume_job
        elif job_meta_path.is_file() and not args.force:
            try:
                job_id = json.loads(job_meta_path.read_text(encoding="utf-8")).get("jobId")
            except ValueError:
                job_id = None
        if not job_id:
            opt = {
                "useDocOrientationClassify": bool(args.doc_orientation),
                "useDocUnwarping": bool(args.doc_unwarping),
                "useChartRecognition": bool(args.chart_recognition),
            }
            job_id = _paddleocr_submit_job(cfg, pdf, opt)
            _write(job_meta_path, json.dumps(
                {"jobId": job_id, "pdf": str(pdf), "model": model,
                 "base_url": cfg["base_url"], "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%S")},
                ensure_ascii=False, indent=2))
            print(f"  PaddleOCR-VL job submitted: {job_id}", file=sys.stderr)
        done = _paddleocr_poll_job(cfg, job_id, timeout=args.timeout,
                                   interval=args.poll_interval)
        json_url = ((done.get("resultUrl") or {}).get("jsonUrl") or "")
        if not json_url:
            raise SystemExit("PaddleOCR-VL 任务完成但没有 resultUrl.jsonUrl")
        texts, saved_imgs = _download_paddleocr_results(json_url, out_dir)
        if args.pages:
            texts = texts[:int(args.pages)]
        for i, t in enumerate(texts, 1):
            _write(pages_dir / f"page-{i:02d}.md", t + "\n")
            manifest.append({"page": i, "file": str(pages_dir / f"page-{i:02d}.md"),
                             "cached": False, "chars": len(t)})
        _write(out_dir / "ocr_meta.json", json.dumps(
            {"pdf": str(pdf), "backend": "paddleocr-job", "base_url": cfg["base_url"],
             "model": model, "requested_model": cfg["model"], "warning": warning,
             "job_id": job_id, "pages": manifest, "images": len(saved_imgs),
             "raw_md": str(out_dir / "raw.md"),
             "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S")},
            ensure_ascii=False, indent=2))
    else:
        # 兼容旧的 OpenAI 兼容 vision-chat 通道（如 SiliconFlow）
        model, warning = resolve_ocr_model(cfg, cfg["model"] or OPENAI_OCR_MODEL)
        if warning:
            print("[warn] " + warning, file=sys.stderr)
        imgs = _pdf_to_images(pdf, out_dir / "_page_images", dpi=args.dpi)
        limit = len(imgs) if not args.pages else min(len(imgs), int(args.pages))
        texts = []
        for i, img in enumerate(imgs[:limit], 1):
            page_file = pages_dir / f"page-{i:02d}.md"
            if page_file.is_file() and not args.force:
                text = clean_ocr_text(page_file.read_text(encoding="utf-8"))
                cached = True
            else:
                text = _ocr_page(cfg, model, img, timeout=args.timeout)
                _write(page_file, text + "\n")
                cached = False
            texts.append(text)
            manifest.append({"page": i, "file": str(page_file), "cached": cached,
                             "chars": len(text)})
            print(f"  page {i}/{limit} {'cached' if cached else 'ocr'} {len(text)} chars",
                  file=sys.stderr)
        _write(out_dir / "ocr_meta.json", json.dumps(
            {"pdf": str(pdf), "backend": "openai-vision", "base_url": cfg["base_url"],
             "model": model, "requested_model": cfg["model"], "warning": warning,
             "pages": manifest, "raw_md": str(out_dir / "raw.md"),
             "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S")},
            ensure_ascii=False, indent=2))
    raw_path = out_dir / "raw.md"
    _write(raw_path, "\n\n".join(
        f"<!-- page {i} -->\n{t.strip()}\n" for i, t in enumerate(texts, 1)))
    if not (out_dir / "ocr_meta.json").is_file():
        _write(out_dir / "ocr_meta.json", json.dumps(
            {"pdf": str(pdf), "backend": "paddleocr-job" if use_official else "openai-vision",
             "base_url": cfg["base_url"], "model": model,
             "pages": manifest, "raw_md": str(raw_path),
             "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S")},
            ensure_ascii=False, indent=2))
    _json_out({"ok": True, "raw_md": str(raw_path), "pages": len(texts),
               "backend": "paddleocr-job" if use_official else "openai-vision",
               "model": model, "warning": warning})
    return 0


# ================================================================ 3. 卷面解析 / 归一 / 校验

def _parse_callout(lines: list[str], i: int) -> tuple[dict, int]:
    body: list[str] = []
    i += 1
    while i < len(lines):
        ln = lines[i]
        if ln.startswith(">"):
            body.append(ln[1:].lstrip() if ln[1:2] == " " else ln[1:])
        elif not ln.strip():
            # callout 内空行可以，连续两个空行结束
            if i + 1 < len(lines) and not lines[i + 1].strip():
                i += 1
                break
            body.append("")
        else:
            break
        i += 1
    answer, explain, conclusion = "", "", ""
    for ln in body:
        s = ln.strip()
        if not s:
            continue
        if not answer and not s.startswith("**"):
            answer = s
        if s.startswith("**结论：**") or s.startswith("**结论:**"):
            conclusion = re.sub(r"^\*\*结论[：:]\*\*\s*", "", s).strip()
    seg, on = [], False
    for ln in body:
        s = ln.strip()
        if s.startswith("**解析：**") or s.startswith("**解析:**"):
            on = True
            seg.append(re.sub(r"^\*\*解析[：:]\*\*\s*", "", s))
        elif s.startswith("**结论：**") or s.startswith("**结论:**"):
            on = False
        elif on:
            seg.append(s)
    explain = "\n".join(x for x in seg if x != "").strip()
    return {"answer": answer, "explain": explain, "conclusion": conclusion}, i


def parse_paper(md: str) -> dict:
    """按 GESP 标准 v1.2 把卷面拆成 single / judge / code 结构。"""
    lines = (md or "").splitlines()
    issues: list[str] = []
    sections: dict[str, tuple[int, int]] = {}
    for idx, ln in enumerate(lines):
        if re.match(r"^###\s+1\s+单选题", ln):
            sections["single"] = (idx, len(lines))
        elif re.match(r"^###\s+2\s+判断题", ln):
            sections["judge"] = (idx, len(lines))
        elif re.match(r"^###\s+3\s+编程题", ln):
            sections["code"] = (idx, len(lines))
    order = sorted(sections.items(), key=lambda kv: kv[1][0])
    bounds = {}
    for j, (kind, (start, _)) in enumerate(order):
        end = order[j + 1][1][0] if j + 1 < len(order) else len(lines)
        bounds[kind] = (start + 1, end)
    if not bounds:
        issues.append("没有找到三大题节标题")

    def parse_obj(start: int, end: int) -> list[dict]:
        out, i = [], start
        while i < end:
            m = _RE_Q_STEM.match(lines[i])
            if not m:
                i += 1
                continue
            num, stem = int(m.group(1)), m.group(2).strip()
            i += 1
            extra: list[str] = []
            options: list[dict] = []
            call = {"answer": "", "explain": "", "conclusion": ""}
            while i < end and not _RE_Q_STEM.match(lines[i]) \
                    and not re.match(r"^###\s", lines[i]):
                ln = lines[i]
                if _RE_ANSWER_HEAD.match(ln):
                    call, i = _parse_callout(lines, i)
                    continue
                om = _RE_OPTION.match(ln)
                if om:
                    options.append({"key": om.group(1), "text": om.group(2).strip()})
                elif _RE_IMAGE_LINE.match(ln) or ln.strip().startswith("```"):
                    extra.append(ln)
                    if ln.strip().startswith("```"):
                        i += 1
                        while i < end and not lines[i].strip().startswith("```"):
                            extra.append(lines[i])
                            i += 1
                        if i < end:
                            extra.append(lines[i])
                elif ln.strip() and not call.get("answer") and options:
                    extra.append(ln)
                elif ln.strip() and not options:
                    extra.append(ln)
                i += 1
            q = {"num": num, "stem": stem, "stem_extra": extra,
                 "options": options, **call}
            out.append(q)
        return out

    def parse_code(start: int, end: int) -> list[dict]:
        progs, i = [], start
        while i < end:
            m = _RE_PROB_HEAD.match(lines[i])
            if not m:
                i += 1
                continue
            sec_no, idx, rest = m.group(1), int(m.group(2)), m.group(3).strip()
            i += 1
            meta: dict = {}
            subs: list[dict] = []
            cur = {"name": "_preamble", "no": "", "lines": []}
            subs.append(cur)
            while i < end and not _RE_PROB_HEAD.match(lines[i]) \
                    and not re.match(r"^###\s", lines[i]):
                ln = lines[i]
                mm = _RE_META.match(ln)
                if mm and cur["name"] == "_preamble":
                    meta[mm.group(1).strip()] = mm.group(2).strip()
                    i += 1
                    continue
                sm = _RE_SUB_HEAD.match(ln)
                if sm:
                    cur = {"name": sm.group(2).strip(), "no": (sm.group(1) or "").strip(),
                           "lines": [ln]}
                    subs.append(cur)
                    i += 1
                    continue
                cur["lines"].append(ln)
                i += 1
            progs.append({"section": sec_no, "index": idx, "title_heading": rest,
                          "meta": meta, "subsections": subs})
        return progs

    single = parse_obj(*bounds["single"]) if "single" in bounds else []
    judge = parse_obj(*bounds["judge"]) if "judge" in bounds else []
    code = parse_code(*bounds["code"]) if "code" in bounds else []
    if "single" not in bounds:
        issues.append("缺少单选题题节")
    if "judge" not in bounds:
        issues.append("缺少判断题题节")
    if "code" not in bounds:
        issues.append("缺少编程题题节")
    return {"sections": list(bounds), "issues": issues,
            "single": single, "judge": judge, "code": code,
            "counts": {"single": len(single), "judge": len(judge),
                       "code": len(code)}}


def _html_table_to_md(html_table: str) -> str:
    """把简单 HTML table（PaddleOCR-VL 合并单元格输出）转成 Markdown 表格。"""
    import html as _html
    table = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html_table,
                   flags=re.S | re.I)
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table, flags=re.S | re.I):
        cells = []
        for td in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I):
            txt = re.sub(r"<[^>]+>", " ", td)
            txt = re.sub(r"\s+", " ", _html.unescape(txt)).strip()
            cells.append(txt.replace("|", "\\|"))
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    cols = max(len(r) for r in rows)
    rows = [r + [""] * (cols - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |",
           "| " + " | ".join(["---"] * cols) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(out)


def normalize_paper(raw: str) -> str:
    """确定性版式归一：去掉 PDF 噪音、统一标题/编号/选项/围栏/表格/空行。"""
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.lstrip("\ufeff")
    # HTML 表格（官方 OCR Job API 的判断题答案表常见形态）先转 Markdown 表格
    text = re.sub(r"<table\b[^>]*>.*?</table>",
                  lambda m: "\n" + _html_table_to_md(m.group(0)) + "\n",
                  text, flags=re.S | re.I)
    if text.startswith("---"):
        m = re.match(r"^---\n.*?\n---\n?", text, re.S)
        if m:
            text = text[m.end():]
    out: list[str] = []
    in_fence = False
    for ln in text.splitlines():
        s = ln.rstrip()
        if s.strip().startswith("```") or s.strip().startswith("~~~"):
            if not in_fence:
                lang = s.strip().lstrip("`~").strip().lower()
                if lang in ("c++", "c", "cc", "cpp17"):
                    lang = "cpp"
                elif lang in ("txt", "plain", "textplain", ""):
                    lang = "text" if lang in ("txt", "plain", "textplain") else ""
                if lang:
                    s = "```" + lang
                in_fence = True
            else:
                s = "```"
                in_fence = False
            out.append(s)
            continue
        if in_fence:
            # 代码注释里的裸 > 会被 Obsidian 当作引用续行
            out.append(s)
            continue
        if re.match(r"^\s*<!--\s*page\s+\d+\s*-->\s*$", s):
            continue
        if re.match(r"^\s*\d+\s*/\s*\d+\s*$", s):
            continue  # 页脚 1 / 8
        pm = re.match(r"^\s*([123])\s*[.、]?\s*(单选题|判断题|编程题)\s*[（(]", s)
        if pm and not s.lstrip().startswith("#"):
            out.append({"1": SECTION_SINGLE, "2": SECTION_JUDGE,
                        "3": SECTION_CODE}[pm.group(1)])
            continue
        if re.match(r"^\s*#\s+", s):
            continue  # 无 H1
        if re.match(r"^\s*---+\s*$", s):
            continue
        st = s.strip()
        if re.search(r"单选题", st) and re.match(r"^#{1,3}\s", st):
            out.append(SECTION_SINGLE); continue
        if re.search(r"判断题", st) and re.match(r"^#{1,3}\s", st):
            out.append(SECTION_JUDGE); continue
        if re.search(r"编程题", st) and re.match(r"^#{1,3}\s", st) \
                and not re.match(r"^####", st):
            # `### 3.1 编程题 1` 是编程题单题标题，不是题节标题
            m_prob = re.match(r"^#{1,3}\s+([123]\.\d+)\s+编程题\s*(\d+).*$", st)
            if m_prob:
                out.append(f"#### {m_prob.group(1)} 编程题 {m_prob.group(2)}")
                continue
            if not re.match(r"^#{1,3}\s+3\.\d+", st):
                out.append(SECTION_CODE); continue
        # 编程题内部小节标题层级修正（OCR 常见 #### 3.1.1 → ##### 3.1.1）
        m_sub = re.match(r"^####\s+(\d+\.\d+(?:\.\d+)+)\s+(.+)$", st)
        if m_sub:
            out.append(f"##### {m_sub.group(1)} {m_sub.group(2)}")
            continue
        m_samp = re.match(r"^(\d+\.\d+\.\d+(?:\.\d+)?)\s+(输入样例|输出样例)\s*(.*)$", st)
        if m_samp:
            out.append(f"###### {m_samp.group(1)} {m_samp.group(2)}{(' ' + m_samp.group(3).strip()) if m_samp.group(3).strip() else ''}")
            continue
        # 元数据项目符号归一：`• 试题名称：xxx` → `- **试题名称**：xxx`
        m_meta = re.match(r"^[•·]\s*(爱思创OJ题号|试题名称|时间限制|内存限制)\s*[:：]\s*(.*)$", s)
        if m_meta:
            out.append(f"- **{m_meta.group(1)}**：{m_meta.group(2).strip()}")
            continue
        s = re.sub(r"^\*\*第\s*(\d+)\s*题\s*\*\*", r"**第 \1 题**", s)
        s = re.sub(r"^第\s*(\d+)\s*题\s*", r"**第 \1 题** ", s)
        s = re.sub(r"^[☐□▪•·√]\s*([A-D])\s*[.．、]\s*", r"\1. ", s)
        s = re.sub(r"^([A-D])\s*[、.．:：]\s*", lambda m: m.group(1) + ". ", s)
        # 行内公式 \(...\) / \[...\] → $...$
        s = re.sub(r"\\\((.*?)\\\)", lambda m: "$" + m.group(1) + "$", s)
        s = re.sub(r"\\\[(.*?)\\\]", lambda m: "$" + m.group(1) + "$", s)
        # 统一行内公式空格：`$ x $` → `$x$`（不碰代码块）
        s = re.sub(r"\$\s+([^$\n]+?)\s+\$", lambda m: "$" + m.group(1).strip() + "$", s)
        s = re.sub(r"^\s*#{1,2}\s*([123])\s*[.、]?\s*(单选题|判断题|编程题).*$",
                   lambda m: {"1": SECTION_SINGLE, "2": SECTION_JUDGE,
                              "3": SECTION_CODE}.get(m.group(1), m.group(0)), s)
        s = re.sub(r"^\s*#{2,3}\s*【?\s*输入\s*】?\s*$", "## 输入格式", s)
        s = re.sub(r"^\s*#{2,3}\s*【?\s*输出\s*】?\s*$", "## 输出格式", s)
        if "✓" in s or "✗" in s or "✕" in s:
            s = s.replace("✓", "正确").replace("✗", "错误").replace("✕", "错误")
        out.append(s)
    res = "\n".join(out)
    res = re.sub(r"\n{3,}", "\n\n", res).strip() + "\n"
    return res


def validate_paper(md: str, mode: str = "draft",
                   images: set[str] | None = None) -> dict:
    parsed = parse_paper(md)
    errors: list[str] = list(parsed["issues"])
    warnings: list[str] = []
    draft = mode == "draft"
    single, judge, code = parsed["single"], parsed["judge"], parsed["code"]
    if parsed["sections"]:
        for kind, want in (("single", 15), ("judge", 10), ("code", 2)):
            got = parsed["counts"][kind]
            if got != want:
                msg = f"{kind} 题量 {got}，标准要求 {want}"
                (warnings if draft else errors).append(msg)
    for ln in md.splitlines():
        m = re.match(r"```\s*([A-Za-z0-9+#-]+)\s*$", ln.strip())
        if m and m.group(1).lower() not in ("cpp", "text"):
            msg = f"代码围栏语言 {m.group(1)!r} 不在白名单（只允许 cpp/text）"
            (warnings if draft else errors).append(msg)
    for word in ("✓", "✕", "正确答案是"):
        if word in md:
            errors.append(f"出现禁词 {word!r}（标准 §4 答案体例）")
            break
    for q in single:
        n = q["num"]
        ans = (q.get("answer") or "").strip()
        if ans in ("", "待填"):
            (warnings if draft else errors).append(f"单选第 {n} 题答案未填")
        elif not re.fullmatch(r"[A-D]", ans):
            errors.append(f"单选第 {n} 题答案体例不对：{ans!r}")
        if len(q.get("options") or []) != 4:
            msg = f"单选第 {n} 题选项数 {len(q.get('options') or [])}（标准 4 个）"
            (warnings if draft else errors).append(msg)
        if (q.get("explain") or "").strip() in ("", "待补"):
            (warnings if draft else errors).append(f"单选第 {n} 题解析未补")
    for q in judge:
        n = q["num"]
        ans = (q.get("answer") or "").strip()
        if ans in ("", "待填"):
            (warnings if draft else errors).append(f"判断第 {n} 题答案未填")
        elif ans not in ("正确", "错误"):
            errors.append(f"判断第 {n} 题答案体例不对：{ans!r}")
        if (q.get("explain") or "").strip() in ("", "待补"):
            (warnings if draft else errors).append(f"判断第 {n} 题解析未补")
    refs = set(re.findall(r"!\[[^\]]*\]\(images/([^)]+)\)", md))
    if refs and images is not None:
        missing = sorted(n for n in refs if n not in images)
        if missing:
            msg = f"卷面引用了 {len(missing)} 张缺失图片：{'、'.join(missing[:5])}"
            (warnings if draft else errors).append(msg)
    return {"ok": not errors, "mode": mode, "errors": errors,
            "warnings": warnings, "counts": parsed["counts"]}


def cmd_normalize(args) -> int:
    raw = _read(args.input)
    out = normalize_paper(raw)
    _write(args.out, out)
    report = validate_paper(out, args.mode)
    _json_out({"ok": report["ok"], "out": str(Path(args.out).expanduser()),
               "validation": report})
    return 0 if report["ok"] or args.mode == "draft" else 1


def cmd_validate(args) -> int:
    md = _read(args.paper)
    images = None
    if args.paper:
        img_dir = Path(args.paper).expanduser().parent / "images"
        if img_dir.is_dir():
            images = {p.name for p in img_dir.iterdir() if p.is_file()}
    report = validate_paper(md, args.mode, images)
    if args.out:
        _write(args.out, json.dumps(report, ensure_ascii=False, indent=2))
    if args.json:
        _json_out(report)
    else:
        print(("OK" if report["ok"] else "FAIL") + f" counts={report['counts']}")
        for e in report["errors"]:
            print("  ERROR:", e)
        for w in report["warnings"]:
            print("  WARN :", w)
    return 0 if report["ok"] else 1


# ================================================================ 4. 解析质量门禁 / Typst

def _section_text(prog: dict, name_kw: str) -> str:
    for sub in prog.get("subsections") or []:
        if name_kw in sub["name"]:
            body = "\n".join(sub["lines"][1:]).strip()
            return body
    return ""


def _program_samples(prog: dict) -> list[tuple[str, str]]:
    text = "\n".join("\n".join(s["lines"]) for s in prog.get("subsections") or []
                     if "样例" in s["name"])
    fences = re.findall(r"```(?:text)?\n(.*?)\n```", text, re.S)
    pairs = []
    for i in range(0, len(fences) - 1, 2):
        a, b = fences[i], fences[i + 1]
        if a.strip() or b.strip():
            pairs.append((a.rstrip() + "\n", b.rstrip() + "\n"))
    return pairs


def _program_code(prog: dict) -> str:
    text = _section_text(prog, "参考程序")
    m = re.search(r"```(?:cpp|c\+\+)?\n(.*?)\n```", text, re.S)
    return m.group(1).strip("\n") if m else ""


def check_programs(parsed: dict, workdir: Path | None = None) -> list[dict]:
    reports = []
    if not parsed.get("code"):
        return [{"ok": False, "error": "没有解析出编程题"}]
    for p in parsed["code"]:
        code = _program_code(p)
        title = p.get("meta", {}).get("试题名称") or p.get("title_heading") or f"T{p['index']}"
        rep = {"index": p["index"], "title": title, "compile_ok": False,
               "samples_ok": False, "samples": len(_program_samples(p)),
               "errors": []}
        if not code:
            rep["errors"].append("缺少参考程序 cpp 围栏")
            reports.append(rep); continue
        if not shutil.which("g++"):
            rep["errors"].append("未找到 g++（跳过编译门禁）")
            rep["skipped"] = True
            reports.append(rep); continue
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td) if workdir is None else workdir
            td_p.mkdir(parents=True, exist_ok=True)
            src = td_p / f"T{p['index']}.cpp"
            exe = td_p / f"T{p['index']}.exe"
            src.write_text(code, encoding="utf-8")
            cp = subprocess.run(["g++", "-std=c++17", "-O2", "-o", str(exe), str(src)],
                                capture_output=True, text=True, timeout=120)
            rep["compile_ok"] = cp.returncode == 0
            if cp.returncode != 0:
                rep["errors"].append("编译失败：" + (cp.stderr or "")[-1200:])
            else:
                ok_all = True
                for si, (inp, expected) in enumerate(_program_samples(p), 1):
                    try:
                        rp = subprocess.run([str(exe)], input=inp, capture_output=True,
                                            text=True, timeout=10)
                    except Exception as e:  # noqa: BLE001
                        rep["errors"].append(f"样例 {si} 运行失败：{e}")
                        ok_all = False; continue
                    if rp.returncode != 0:
                        rep["errors"].append(f"样例 {si} 非零退出：{rp.stderr[-200:]}")
                        ok_all = False
                    elif rp.stdout.strip() != expected.strip():
                        rep["errors"].append(
                            f"样例 {si} 输出不一致（期望 {expected.strip()!r}，"
                            f"实际 {rp.stdout.strip()!r}）")
                        ok_all = False
                rep["samples_ok"] = ok_all
        rep["ok"] = rep["compile_ok"] and (rep["samples_ok"] or rep["samples"] == 0)
        reports.append(rep)
    return reports


def cmd_analysis_check(args) -> int:
    md = _read(args.paper)
    v = validate_paper(md, "submit")
    parsed = parse_paper(md)
    progs = []
    if args.compile:
        progs = check_programs(parsed)
        if any(r.get("skipped") for r in progs):
            pass
    else:
        for p in parsed["code"]:
            progs.append({"index": p["index"],
                          "title": p.get("meta", {}).get("试题名称") or "",
                          "has_analysis": bool(_section_text(p, "解析")),
                          "has_code": bool(_program_code(p))})
    errors = list(v["errors"])
    for p in progs:
        if args.compile and not p.get("ok") and not p.get("skipped"):
            errors.append(f"编程题 {p.get('index')} 参考程序门禁未过："
                          + "; ".join(p.get("errors") or []))
        if not args.compile:
            if not p.get("has_analysis"):
                errors.append(f"编程题 {p.get('index')} 缺少「题目解析」小节")
            if not p.get("has_code"):
                errors.append(f"编程题 {p.get('index')} 缺少「参考程序」")
    result = {"ok": not errors, "paper": str(Path(args.paper).expanduser()),
              "validation": v, "programs": progs, "errors": errors}
    if args.out:
        _write(args.out, json.dumps(result, ensure_ascii=False, indent=2))
    _json_out(result)
    return 0 if result["ok"] else 1


# ---- Markdown / LaTeX → Typst ----

def latex_to_typst(expr: str) -> str:
    s = expr.strip()
    repl = [
        (r"\\left|\\right", ""), (r"\\leq?|\\leqslant", " lt.eq "),
        (r"\\geq?|\\geqslant", " gt.eq "), (r"\\neq?|\\ne", " != "),
        (r"\\times", " times "), (r"\\cdot", " dot "), (r"\\div", " div "),
        (r"\\to|\\rightarrow", " arrow.r "), (r"\\leftarrow", " arrow.l "),
        (r"\\in", " in "), (r"\\notin", " in.not "), (r"\\subseteq", " subset.eq "),
        (r"\\infty", " infinity "), (r"\\sum", " sum "), (r"\\prod", " product "),
        (r"\\log", " log "), (r"\\sin", " sin "), (r"\\cos", " cos "),
        (r"\\min", " min "), (r"\\max", " max "), (r"\\dots|\\ldots", " dots "),
        (r"\\cdots", " dots.c "), (r"\\quad|\\qquad|\\,|\\;|\\!", " "),
        (r"\\bmod", " mod "), (r"\\pmod", " mod "),
        (r"\\mid", " mid "), (r"\\lfloor", " ⌊ "), (r"\\rfloor", " ⌋ "),
        (r"\\oplus", " ⊕ "), (r"\\otimes", " ⊗ "),
        (r"\\%", "%"), (r"\\\{", "{"), (r"\\\}", "}"),
    ]
    for pat, rep in repl:
        s = re.sub(pat, rep, s)
    # \frac{a}{b} / \dfrac
    for _ in range(4):
        s2 = re.sub(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", s)
        if s2 == s:
            break
        s = s2
    for _ in range(3):
        s2 = re.sub(r"\\d?binom\{([^{}]*)\}\{([^{}]*)\}", r"C_(\1)^(\2)", s)
        s2 = re.sub(r"\\d?binom\s*([0-9A-Za-z])\s*([0-9A-Za-z])", r"C_(\1)^(\2)", s2)
        if s2 == s:
            break
        s = s2
    s = re.sub(r"\\sqrt\{([^{}]*)\}", r"sqrt(\1)", s)
    s = re.sub(r"\\text\{([^{}]*)\}", r"\"\1\"", s)
    s = re.sub(r"\^\{([^{}]*)\}", r"^(\1)", s)
    s = re.sub(r"_\{([^{}]*)\}", r"_(\1)", s)
    s = s.replace("\\", "")
    typst_words = {
        "lt", "eq", "gt", "ne", "le", "ge", "mod", "times", "dot", "div",
        "arrow", "r", "l", "in", "not", "subset", "infinity", "sum", "product",
        "log", "sin", "cos", "min", "max", "dots", "c", "sqrt", "floor", "ceil",
        "binom", "alpha", "beta", "gamma", "pi", "theta", "lambda", "and", "or",
    }
    s = re.sub(r"\b([A-Za-z]{2,})\b",
               lambda m: m.group(1) if m.group(1) in typst_words
               else '"' + m.group(1) + '"', s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def md_inline_to_typst(text: str) -> str:
    """把一行 Markdown 文本转为可放进 Typst 标记的文本（保留公式/代码/加粗）。"""
    out = []
    i = 0
    while i < len(text):
        if text[i] == "`":
            j = text.find("`", i + 1)
            if j > i:
                code = text[i + 1:j]
                out.append("#raw(" + json.dumps(code, ensure_ascii=False) + ")")
                i = j + 1
                continue
        if text[i] == "$":
            # 找到配对的行内公式 $，避免吞掉下一条
            j = text.find("$", i + 1)
            if j > i:
                out.append("$" + latex_to_typst(text[i + 1:j]) + "$")
                i = j + 1
                continue
        ch = text[i]
        if ch == "#":
            out.append("\\#")
        elif ch == "@":
            out.append("\\@")
        elif ch == "<":
            out.append("<")
        else:
            out.append(ch)
        i += 1
    s = "".join(out)
    s = re.sub(r"\*\*(.+?)\*\*", r"*\1*", s)
    return s


def md_block_to_typst(text: str) -> str:
    lines = (text or "").splitlines()
    out = []
    i = 0
    while i < len(lines):
        s = lines[i].rstrip()
        if not s.strip():
            out.append(""); i += 1; continue
        # 独立显示公式 $$ ... $$（单行或多行）
        if s.strip().startswith("$$"):
            buf = []
            first = s.strip()[2:]
            if first.endswith("$$") and len(first) > 2:
                buf.append(first[:-2]); i += 1
            else:
                if first:
                    buf.append(first)
                i += 1
                while i < len(lines):
                    t = lines[i].strip()
                    if t.endswith("$$"):
                        buf.append(t[:-2]); i += 1; break
                    buf.append(t); i += 1
            out.append("$" + latex_to_typst(" ".join(buf)) + "$")
            continue
        if re.match(r"^\s*[-*]\s+", s):
            out.append("- " + md_inline_to_typst(re.sub(r"^\s*[-*]\s+", "", s)))
        elif re.match(r"^\s*\d+\.\s+", s):
            out.append("+ " + md_inline_to_typst(re.sub(r"^\s*\d+\.\s+", "", s)))
        elif re.match(r"^\s*#{1,6}\s+", s):
            out.append("=== " + md_inline_to_typst(re.sub(r"^\s*#{1,6}\s+", "", s)))
        else:
            out.append(md_inline_to_typst(s))
        i += 1
    return "\n".join(out).strip()


_TYPST_CONF = '''// 自动生成：ascHelper GESP 解析
#let conf(course: "CCF 编程能力等级认证", title: "C++ 模拟测试 · 解析",
          date: "", doc) = {
  show text: set text(features: (calt: 0, liga: 0, dlig: 0))
  show raw.where(block: true): code => block(
    above: 0.5em, below: 0.5em, breakable: true,
    text(size: 9.5pt)[
      #grid(columns: (auto, 1.2em, auto), row-gutter: 0.32em,
        ..for line in code.lines {
          (text(fill: gray)[#line.number], [], line.body)
        })
    ],
  )
  set page(paper: "a4", margin: 2cm, numbering: "1")
  set text(font: ((name: "fira code", covers: "latin-in-cjk"), "Consolas",
                  "Menlo", "DejaVu Sans Mono", "LXGW WenKai", "Noto Serif CJK SC",
                  "Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei",
                  "PingFang SC", "SimSun", "Songti SC"), size: 11.5pt, lang: "zh")
  set par(justify: true, leading: 1.02em, spacing: 0.72em)
  align(center, text(19pt)[*#course*\\ #title])
  align(center, text(14pt)[#date])
  v(0.5em)
  set heading(numbering: "1.1.1")
  show heading: it => if it.level <= 2 {
    block(above: 1.4em, below: 0.6em, it)
  } else {
    block(above: 1.2em, below: 0.4em, text(size: 11.5pt, weight: "bold", it))
  }
  doc
}
#let sep = v(0.85em)
#let ans(body) = text(fill: rgb("#C00000"))[*答案：#body*]
'''


def generate_typst(paper_md: str, *, course: str = "CCF 编程能力等级认证",
                   title: str = "C++ GESP 真题 · 解析", date: str = "",
                   out_dir: Path | None = None) -> str:
    parsed = parse_paper(paper_md)
    out_dir = out_dir or Path.cwd()
    assets = out_dir / ".gesp_typst_assets"
    assets.mkdir(parents=True, exist_ok=True)
    lines: list[str] = [
        f"// GESP 解析自动生成 · {time.strftime('%Y-%m-%d %H:%M:%S')}",
        _TYPST_CONF.strip(), "",
        f"#show: doc => conf(course: {json.dumps(course, ensure_ascii=False)}, "
        f"title: {json.dumps(title, ensure_ascii=False)}, "
        f"date: {json.dumps(date, ensure_ascii=False)}, doc)",
        "", "= 答案速查", "",
    ]
    single = parsed["single"]
    judge = parsed["judge"]
    lines.append("单选题（每题 2 分）：")
    lines.append("")
    for start in range(0, len(single), 8):
        chunk = single[start:start + 8]
        nums = ", ".join(f"[{q['num']}]" for q in chunk)
        anss = ", ".join(f"[{q['answer'] or '?'}]" for q in chunk)
        lines.append("#align(center)[")
        lines.append(f"  #table(columns: {len(chunk) + 1}, align: center, stroke: none, "
                     "table.hline(start: 0),")
        lines.append(f"    table.header([*题号*], {nums}), table.hline(start: 0),")
        lines.append(f"    [*答案*], {anss}, table.hline(start: 0),")
        lines.append("  )")
        lines.append("]")
        lines.append("")
    lines.append("判断题（每题 2 分）：")
    lines.append("")
    for start in range(0, len(judge), 10):
        chunk = judge[start:start + 10]
        nums = ", ".join(f"[{q['num']}]" for q in chunk)
        anss = ", ".join(f"[{q['answer'] or '?'}]" for q in chunk)
        lines.append("#align(center)[")
        lines.append(f"  #table(columns: {len(chunk) + 1}, align: center, stroke: none, "
                     "table.hline(start: 0),")
        lines.append(f"    table.header([*题号*], {nums}), table.hline(start: 0),")
        lines.append(f"    [*答案*], {anss}, table.hline(start: 0),")
        lines.append("  )")
        lines.append("]")
        lines.append("")
    prog_summary = "；".join(
        f"T{p['index']} {p.get('meta', {}).get('试题名称', '')}"
        for p in parsed["code"]) or "无"
    lines.append(f"编程题：{md_inline_to_typst(prog_summary)}。")
    lines.append("")
    lines.append("= 单选题解析")
    lines.append("")
    for q in single:
        lines.append(f"*第 {q['num']} 题* #ans[{q['answer'] or '?'}] \\")
        body = md_block_to_typst(q.get("explain") or "（解析待补）")
        lines.append(body)
        lines.append("")
        lines.append("#sep")
        lines.append("")
    lines.append("= 判断题解析")
    lines.append("")
    for q in judge:
        lines.append(f"*第 {q['num']} 题* #ans[{q['answer'] or '?'}] \\")
        body = md_block_to_typst(q.get("explain") or "（解析待补）")
        lines.append(body)
        lines.append("")
        lines.append("#sep")
        lines.append("")
    lines.append("= 编程题解析")
    lines.append("")
    for p in parsed["code"]:
        name = p.get("meta", {}).get("试题名称") or p.get("title_heading") or f"编程题 {p['index']}"
        lines.append(f"== 编程题 {p['index']}　{md_inline_to_typst(name)}")
        lines.append("")
        analysis = _section_text(p, "解析") or "（题目解析待补）"
        # 去掉可能夹带的参考程序段
        analysis = re.split(r"^#####\s", analysis, flags=re.M)[0].strip()
        if analysis:
            lines.append("=== 题意与思路")
            lines.append("")
            lines.append(md_block_to_typst(analysis))
            lines.append("")
        code = _program_code(p)
        if code:
            rel = f"T{p['index']}.cpp"
            (assets / rel).write_text(code + "\n", encoding="utf-8")
            lines.append("=== 参考程序")
            lines.append("")
            lines.append(f'#raw(read("{assets.name}/{rel}"), block: true, lang: "cpp")')
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def cmd_typst(args) -> int:
    md = _read(args.paper)
    parsed = parse_paper(md)
    meta = parsed.get("code") or []
    level = args.level
    year = args.year
    month = args.month
    if not (level and year and month) and meta:
        pass
    course = args.course or "CCF 编程能力等级认证"
    title = args.title or "C++ GESP 真题 · 解析"
    date = args.date or ""
    out_typ = Path(args.out).expanduser().resolve()
    out_typ.parent.mkdir(parents=True, exist_ok=True)
    source = generate_typst(md, course=course, title=title, date=date,
                            out_dir=out_typ.parent)
    _write(out_typ, source)
    result = {"ok": True, "typ": str(out_typ), "pdf": None}
    pdf_path = (Path(args.pdf).expanduser().resolve() if args.pdf
                else out_typ.with_suffix(".pdf"))
    if not args.no_compile:
        if not shutil.which("typst"):
            result.update({"ok": False, "error": "未找到 typst 可执行文件，无法导出 PDF"})
            _json_out(result); return 1
        proc = subprocess.run(["typst", "compile", out_typ.name, pdf_path.name],
                              cwd=str(out_typ.parent), capture_output=True, text=True,
                              timeout=180)
        if proc.returncode != 0:
            result.update({"ok": False, "error": "typst 编译失败：" +
                           ((proc.stderr or proc.stdout or "")[-2000:])})
        else:
            result["pdf"] = str(pdf_path)
    _json_out(result)
    return 0 if result["ok"] else 1


# ================================================================ 5. 编程题数据 / 打包 / 上传

def _canonical_math(text: str) -> str:
    """把题面行内公式规范成站点稳定渲染的 LaTeX 写法（与 teacherHelper 存量题一致）。"""
    def fix(m):
        e = m.group(1)
        e = re.sub(r"\\le(?![A-Za-z])", r"\\leq", e)
        e = re.sub(r"\\ge(?![A-Za-z])", r"\\geq", e)
        e = e.replace("\\dots", "\\ldots").replace("\\cdots", "\\cdots")
        e = re.sub(r"\\bmod", r" \\bmod ", e)
        e = re.sub(r"\\(?:leq|geq|times|div|ldots|cdots|le|ge)", lambda x: " " + x.group(0) + " ", e)
        e = re.sub(r"\s+", " ", e).strip()
        e = re.sub(r"\s+([,;:])", r"\1", e)
        return "$" + e + "$"
    return re.sub(r"\$([^$\n]+)\$", fix, text)


def program_statement_md(prog: dict) -> str:
    """把卷面编程题节整理成站点/DataMaker 题面 md（不带 H1 标题，保留样例与数据范围）。"""
    parts: list[str] = []
    keep = ("题目描述", "输入格式", "输出格式", "样例", "数据范围")
    for sub in prog.get("subsections") or []:
        if not any(k in sub["name"] for k in keep):
            continue
        raw = "\n".join(sub["lines"][1:]).strip()
        if "样例" in sub["name"]:
            raw2 = re.sub(r"^######\s+\d+(?:\.\d+)*\s+", "### ", raw, flags=re.M)
            if raw2:
                parts.extend([f"## {sub['name']}", "", raw2.strip(), ""])
        else:
            parts.extend([f"## {sub['name']}", "", raw.strip(), ""])
    return _canonical_math("\n".join(parts).strip() + "\n")


def package_data_zip(src_dir: Path, out_zip: Path) -> dict:
    """从 DataMaker/交付目录提取成对测试点，压成站点要求的根级扁平 N.in/N.out。

    兼容：tests/ 普通文件、tests-archive/*.in.gz|*.ans.gz（DataMaker 归档）、
    根级/普通目录扁平 N.in/N.out；**samples/ 不算测试点**。
    """
    import gzip
    src_dir = Path(src_dir).expanduser()
    tmp = None
    if src_dir.name.endswith(".zip") and src_dir.is_file():
        tmp = tempfile.TemporaryDirectory()
        zipfile.ZipFile(src_dir).extractall(tmp.name)
        src = Path(tmp.name)
    else:
        src = src_dir
    files = [p for p in src.rglob("*") if p.is_file()]
    tests_root_dirs = [d for d in src.rglob("tests") if d.is_dir()]
    picked = []
    origin = str(src)
    if tests_root_dirs:
        picked = [p for d in tests_root_dirs for p in d.rglob("*") if p.is_file()]
        origin = str(tests_root_dirs[0])
    # tests/ 为空时用 DataMaker 的 tests-archive/*.gz（站点只需解压后的内容）
    if not picked:
        arch = [p for p in files if "tests-archive" in p.relative_to(src).parts[:-1]]
        gz_pairs = [p for p in arch if p.suffix.lower() == ".gz"
                    and p.stem.lower().endswith((".in", ".out", ".ans"))]
        if gz_pairs:
            picked = gz_pairs
            origin = str(arch[0].parent)
    if not picked:
        # 没有 tests/ 时只收根级或普通目录里的数据点，**不把 samples/ 当测试点**
        picked = [p for p in files
                  if "samples" not in p.relative_to(src).parts[:-1]
                  and p.suffix.lower() in (".in", ".out", ".ans")]
        origin = str(src)
    points: dict[str, dict] = {}
    for p in picked:
        is_gz = p.suffix.lower() == ".gz"
        base_name = p.stem if is_gz else p.name
        stem, ext = p.stem if is_gz else p.stem, (p.stem.split(".")[-1].lower()
                                                 if is_gz else p.suffix.lower())
        if is_gz:
            # 例如 1.in.gz / 1.ans.gz
            m = re.match(r"^(.+)\.(in|out|ans)$", p.stem, re.I)
            if not m:
                continue
            stem, ext = m.group(1), "." + m.group(2).lower()
        if ext not in (".in", ".out", ".ans"):
            continue
        points.setdefault(stem, {})[ext] = p
    pairs = []
    for stem in sorted(points, key=lambda x: (0, int(x)) if x.isdigit() else (1, x)):
        d = points[stem]
        out = d.get(".out") or d.get(".ans")
        if ".in" in d and out is not None:
            pairs.append((stem, d[".in"], out))
    if not pairs:
        if tmp is not None:
            tmp.cleanup()
        raise SystemExit(f"没有找到成对测试点（N.in + N.out/N.ans）：{origin}"
                         "（tests/ 为空时请先在 DataMaker 生成测试数据；samples/ 不算测试点）")
    if len(pairs) > 200:
        if tmp is not None:
            tmp.cleanup()
        raise SystemExit(f"测试点过多：{len(pairs)}（站点上限 200）")
    out_zip = Path(out_zip).expanduser()
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    def _payload(p: Path) -> bytes:
        if p.suffix.lower() == ".gz":
            return gzip.decompress(p.read_bytes())
        return p.read_bytes()

    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for stem, pin, pout in pairs:
            zf.writestr(f"{stem}.in", _payload(pin))
            zf.writestr(f"{stem}.out", _payload(pout))
    info = {"zip": str(out_zip), "points": len(pairs),
            "bytes": out_zip.stat().st_size,
            "names": [stem for stem, _, _ in pairs]}
    if tmp is not None:
        tmp.cleanup()
    return info


def cmd_data_prepare(args) -> int:
    import gen_data
    md = _read(args.paper)
    parsed = parse_paper(md)
    progs = parsed["code"]
    if args.problem < 1 or args.problem > len(progs):
        raise SystemExit(f"编程题序号越界：{args.problem}（卷面共 {len(progs)} 道）")
    prog = progs[args.problem - 1]
    out_dir = Path(args.out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    stmt = program_statement_md(prog)
    stmt_path = out_dir / "statement.md"
    _write(stmt_path, stmt)
    samples = _program_samples(prog)
    if not samples:
        from_fallback = gen_data.parse_samples_from_statement(stmt)
        samples = from_fallback
    if not samples:
        raise SystemExit("编程题里没有提取到成对样例（N.in/N.out）")
    samples_dir = out_dir / "samples"
    samples_dir.mkdir(exist_ok=True)
    for i, (inp, outp) in enumerate(samples, 1):
        _write(samples_dir / f"{i}.in", inp)
        _write(samples_dir / f"{i}.out", outp)
    tl = int(args.time_limit or 1000)
    dmh_arg = args.dmh or _load_gesp_config().get("dmh")
    dmh = gen_data.resolve_dmh(dmh_arg)
    task = gen_data.prepare_agent(
        args.code, stmt, samples, out_dir, dmh=dmh, time_limit_ms=tl,
        spj=args.special_judge,
        name=prog.get("meta", {}).get("试题名称") or args.code)
    _json_out({"ok": True, "problem": args.problem, "code": args.code,
               "statement": str(stmt_path), "samples": len(samples),
               "workspace": task.get("workspace")})
    return 0


def cmd_data_check(args) -> int:
    import gen_data
    out_dir = Path(args.out).expanduser()
    dmh_arg = args.dmh or _load_gesp_config().get("dmh")
    dmh = gen_data.resolve_dmh(dmh_arg)
    res = gen_data.check_agent(args.code, out_dir, dmh=dmh)
    workspace = None
    task_p = out_dir / "agent_task.json"
    if task_p.is_file():
        try:
            workspace = json.loads(task_p.read_text(encoding="utf-8")).get("workspace")
        except ValueError:
            workspace = None
    pk = None
    if args.package:
        if not workspace or not Path(workspace).is_dir():
            raise SystemExit("找不到 DataMaker 工作区（agent_task.json 缺 workspace）；"
                             "无法打包完整测试数据")
        pk = package_data_zip(Path(workspace), out_dir / f"{args.code}_data.zip")
        stmt = out_dir / "statement.md"
        if stmt.is_file():
            _write(out_dir / "statement.md", stmt.read_text(encoding="utf-8"))
        _write(out_dir / "data_package.json",
               json.dumps(pk, ensure_ascii=False, indent=2))
    _json_out({"ok": bool(res["quality_gate"].get("ok")),
               "workspace": workspace,
               "quality_gate": res["quality_gate"],
               "package": pk})
    return 0 if res["quality_gate"].get("ok") else 1


def cmd_data_package(args) -> int:
    src = Path(args.workspace or args.src).expanduser()
    pk = package_data_zip(src, args.out)
    stmt_src = Path(args.statement).expanduser() if args.statement else None
    if not stmt_src:
        for cand in (src / "statement.md", src / "problem" / "statement.md"):
            if cand.is_file():
                stmt_src = cand
                break
    pkg_dir = Path(args.out).expanduser().parent
    if stmt_src and stmt_src.is_file():
        _write(pkg_dir / "statement.md", stmt_src.read_text(encoding="utf-8"))
    title = args.title or ""
    if not title:
        stmt_txt = (Path(stmt_src).read_text(encoding="utf-8")
                    if stmt_src and Path(stmt_src).is_file() else "")
        mt = re.search(r"^#\s+(.+?)\s*$", stmt_txt, re.M)
        title = mt.group(1).strip() if mt else ""
    meta = {"qid": args.qid or "", "title": title,
            "time_limit_ms": int(args.time_limit or 1000),
            "memory_limit_mb": int(args.memory_limit or 256),
            "zip": str(Path(args.out).expanduser()), "points": pk["points"]}
    _write(pkg_dir / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    _json_out({"ok": True, "package": pk, "meta": meta})
    return 0


# ---- 站点未来自 teacherHelper 已实测格式（精简移植） ----

def _extract_samples(md: str) -> list[dict]:
    text = md or ""
    label = re.compile(
        r"\*\*\s*(?:样例\s*)?(输入|输出)(?:\s*(?:样例|示例))?\s*[:：]?\s*\*\*"
        r"|^[ \t]*#{2,6}\s*(?:\d[\d.]*)?\s*(?:样例\s*)?(输入|输出)(?!(?:格式|说明))"
        r"|^[ \t]*(?:【\s*)?(?:样例\s*)?(输入|输出)(?:\s*#\s*\d+)?\s*[:：]?\s*】?[ \t]*$",
        re.M)
    fence = re.compile(r"^[ \t]*(`{3,}|~{3,})", re.M)
    def next_fence(pos):
        m = fence.search(text, pos)
        if not m:
            return None, pos
        ch = m.group(1)[0]
        m2 = re.compile(r"^[ \t]*" + ch + r"{3,}[ \t]*$", re.M).search(text, m.end())
        if not m2:
            return None, pos
        nl = text.find("\n", m.end())
        start = nl + 1 if 0 <= nl < m2.start() else m.end()
        return text[start:m2.start()].strip("\n"), m2.end()
    samples, cur = [], None
    for m in label.finditer(text):
        kind = m.group(1) or m.group(2) or m.group(3)
        content, _ = next_fence(m.end())
        if content is None:
            continue
        if kind == "输入":
            cur = {"input": content, "output": ""}
            samples.append(cur)
        elif cur is not None and not cur["output"]:
            cur["output"] = content
    samples = [s for s in samples if s["input"] and s["output"]]
    if samples:
        return samples
    # 兜底：样例标题节内代码块两两配对
    for m in re.finditer(r"^(#{1,6})\s*[^\n]*(?:样例|示例)[^\n]*$", text, re.M):
        sec_start = m.end()
        lvl = len(m.group(1))
        m_lv = re.search(r"^#{1,%d}\s" % lvl, text[sec_start:], re.M)
        sec = text[sec_start: sec_start + m_lv.start() if m_lv else len(text)]
        fences, pos = [], 0
        while True:
            c, pos2 = next_fence(pos) if pos < len(sec) else (None, pos)
            # next_fence uses outer text；在片段上直接找
            fm = fence.search(sec, pos)
            if not fm:
                break
            ch = fm.group(1)[0]
            fm2 = re.compile(r"^[ \t]*" + ch + r"{3,}[ \t]*$", re.M).search(sec, fm.end())
            if not fm2:
                break
            nl = sec.find("\n", fm.end())
            start = nl + 1 if 0 <= nl < fm2.start() else fm.end()
            fences.append(sec[start:fm2.start()].strip("\n"))
            pos = fm2.end()
        for i in range(0, len(fences) - 1, 2):
            if fences[i] and fences[i + 1]:
                samples.append({"input": fences[i], "output": fences[i + 1]})
    return samples


_AFTER_OUT_HEAD = re.compile(
    r"^(#{1,6})\s*【?\s*(输入输出样例|输入样例|输出样例|样例|说明|提示|数据范围)", re.M)
_HINT_HEAD = re.compile(
    r"^(#{2,6})\s*【?\s*(说明/提示|说明与|说明|提示|数据范围)", re.M)
_BG_HEAD = re.compile(r"^(#{2,6})\s*【?\s*(题目背景|背景)\s*】?", re.M)
_HEADING_ANY = re.compile(r"^#{1,6}\s", re.M)


def _extract_sections(md: str, head_re) -> str:
    text = md or ""
    parts: list[str] = []
    for m in head_re.finditer(text):
        nxt = _HEADING_ANY.search(text, m.end())
        end = nxt.start() if nxt else len(text)
        seg = text[m.start():end].strip()
        if seg:
            parts.append(seg)
    return "\n\n".join(parts)


def _extract_hint(md: str) -> str:
    prompt = _extract_sections(md, _HINT_HEAD)
    return re.sub(r"^#{2,6}\s*【?\s*(?:说明/提示|说明与|说明|提示)\s*】?\s*\n",
                  "", prompt).lstrip("\n")


def _strip_desc_heading(desc: str) -> str:
    # 去掉 DataMaker/题面可能带的 H1 标题行，以及字段同名 `## 题目描述`
    desc = re.sub(r"^\s*#\s+[^\n]*\n+", "", desc, count=1)
    return re.sub(r"^#{1,6}\s*【?\s*(?:题目)?描述\s*】?\s*\n?", "",
                  desc, count=1).lstrip("\n")


def _split_statement(md: str) -> tuple[str, str, str, str]:
    """对齐 teacherHelper `code_problem.split_statement`：切描述/输入/输出/提示。"""
    text = (md or "").strip()
    m_in = re.search(r"^#{2,3}\s*【?\s*输入(格式|说明)\s*】?", text, re.M)
    m_out = re.search(r"^#{2,3}\s*【?\s*输出(格式|说明)\s*】?", text, re.M)
    if not m_in or not m_out or m_out.start() <= m_in.start():
        return _strip_desc_heading(text), "", "", _extract_hint(text)
    desc_raw = text[:m_in.start()]
    for head_re in (_BG_HEAD, _HINT_HEAD):
        while True:
            m_pre = head_re.search(desc_raw)
            if not m_pre:
                break
            nxt = _HEADING_ANY.search(desc_raw, m_pre.end())
            seg_end = nxt.start() if nxt else len(desc_raw)
            desc_raw = desc_raw[:m_pre.start()] + desc_raw[seg_end:]
    desc = _strip_desc_heading(desc_raw.strip())
    inp = text[m_in.end():m_out.start()].strip()
    rest = text[m_out.end():]
    level = len(re.match(r"#+", text[m_out.start():]).group(0))
    cut = len(rest)
    m_kw = _AFTER_OUT_HEAD.search(rest)
    if m_kw:
        cut = m_kw.start()
    m_lv = re.search(r"^#{1,%d}\s" % level, rest, re.M)
    if m_lv:
        cut = min(cut, m_lv.start())
    return desc, inp, rest[:cut].strip(), _extract_hint(text)


def _md_to_site_html(md: str) -> str:
    """Markdown → 爱思创站点富文本 HTML（katex-mathml + hljs 代码块）。"""
    from site_html import md_to_site_html
    return md_to_site_html(md)


def _label_id_by_name(items, name: str, keys: tuple):
    for x in items or []:
        if x.get("id") is None:
            continue
        if any(str(x.get(k) or "").strip() == name for k in keys):
            return int(x["id"])
    return None


def _build_problem_payload(*, qid, title, statement, labels, creater="爱思创",
                           test_case_id=None, test_case_info=None,
                           time_limit=1000, memory_limit=256, samples=None,
                           knowledge=None, subject=None):
    desc, inp, outp, prompt = _split_statement(statement)
    oid = _label_id_by_name((labels or {}).get("origins"), "其他",
                            ("originId", "name"))
    did = _label_id_by_name((labels or {}).get("difficulty"), "其他", ("name",))
    body = {
        "difficultyDenchmarking": str(did or ""), "difficultyRating": 1,
        "_id": qid, "id": "", "creater": creater, "title": title,
        "description": desc, "input_description": inp, "output_description": outp,
        "titlePrompt": prompt, "hint": "",
        "time_limit": int(time_limit), "memory_limit": int(memory_limit),
        "difficulty": "Low", "source": "", "origin": str(oid or ""),
        "visible": True, "share_submission": False, "tags": ["oi"],
        "languages": ["C", "C++", "Golang", "Java", "JavaScript", "Python2", "Python3"],
        "template": {}, "samples": samples or [], "spj": False,
        "spj_language": "C", "spj_code": "", "spj_compile_ok": False,
        "rule_type": "OI",
        "io_mode": {"io_mode": "Standard IO", "input": "input.txt",
                    "output": "output.txt"},
        "isShowScore": "显示分数", "isShowQuestion": "隐藏",
        "tkEnclosure": "",
        "questionTkVideoDto": {"pngs": [], "pngsDescription": "",
                               "videos": [], "videosDescription": ""},
        "knowledge": [int(v) for v in (knowledge or [])],
        "subject": ([int(subject)] if subject else []),
        "videoIdList": [],
    }
    if test_case_id is not None:
        body["test_case_id"] = test_case_id
        body["test_case_score"] = test_case_info or []
    return body


def _client(args):
    from asc_api import AscClient
    return AscClient(base_url=getattr(args, "base_url", None))


def _find_tiku(client, display_id: str, title_hint: str = "") -> dict | None:
    did = (display_id or "").strip()
    if not did or did in ("待确认", "未公布", "待定"):
        return None
    d = client.question_page(did, page=1, page_size=20) or {}
    for r in d.get("records") or []:
        if str(r.get("displayId") or r.get("_id") or "").strip() == did:
            return r
    return None


def _nfkc(s: str) -> str:
    import unicodedata
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s or "")))


def _title_core(title: str) -> str:
    """去掉站点前缀 `[GESP-8.2606.T1]`，用于兼容全半角/部首字符差异比较。"""
    t = re.sub(r"^\s*\[[^\]]+\]\s*", "", str(title or ""))
    return _nfkc(t)


def cmd_site_check(args) -> int:
    md = _read(args.paper)
    parsed = parse_paper(md)
    meta_all = _meta_from_paper(parsed, md)
    for k in ("level", "year", "month"):
        if getattr(args, k, None):
            meta_all[k] = getattr(args, k)
    client = _client(args)
    out = []
    for p in parsed["code"]:
        meta = p.get("meta", {})
        did = (meta.get("爱思创OJ题号") or "").strip()
        name = meta.get("试题名称") or p.get("title_heading") or ""
        rec = _find_tiku(client, did, name)
        match_note = ""
        if not rec and name:
            candidates = []
            # 1) 用卷面级别/年月拼站点标准前缀搜索（ASCII，避开部首字符差异）
            if meta_all.get("level") and meta_all.get("year") and meta_all.get("month"):
                prefix = f"GESP-{meta_all['level']}.{meta_all['year'] % 100:02d}{meta_all['month']:02d}.T{p['index']}"
                d = client.question_page(prefix, page=1, page_size=20) or {}
                candidates = list(d.get("records") or [])
            # 2) 再用题名搜索，按 NFKC 归一化+去前缀精确比对
            if not candidates:
                d = client.question_page(name, page=1, page_size=20) or {}
                candidates = list(d.get("records") or [])
            want = _title_core(name)
            recs = [r for r in candidates
                    if _title_core(r.get("title") or "") == want]
            if not recs and candidates:
                recs = candidates
            if len(recs) == 1:
                rec = recs[0]
                match_note = "标题归一化匹配"
            elif len(recs) > 1:
                out.append({"index": p["index"], "title": name, "ambiguous": recs})
                continue
        item = {"index": p["index"], "title": name,
                "paper_qid": did, "found": bool(rec),
                "qid": (rec or {}).get("displayId") or (rec or {}).get("_id"),
                "record": rec}
        if match_note:
            item["match_note"] = match_note
        out.append(item)
    result = {"ok": True, "items": out,
              "missing": [x for x in out if not x.get("found")]}
    _json_out(result)
    return 0


def _receipt_path(args) -> Path:
    return Path(args.receipt).expanduser() if getattr(args, "receipt", None) \
        else Path(args.out).expanduser() / "receipt.json"


def _load_receipt(path: Path) -> dict:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


def _statement_quality_issues(stmt: str) -> list[str]:
    """题面入口自检：标题重复、输入输出/数据范围切分、公式写法、样例。"""
    issues: list[str] = []
    desc, inp, outp, prompt = _split_statement(stmt)
    if desc.lstrip().startswith("#"):
        issues.append("description 仍以 # 标题开头（应去掉 # 题名 / ## 题目描述）")
    if not prompt:
        issues.append("未抽取到提示/说明/数据范围（titlePrompt 将为空）")
    if not inp or not outp:
        issues.append("未完整切出输入格式/输出格式")
    if not _extract_samples(stmt):
        issues.append("题面没有成对样例（站点建题 samples 必填）")
    legacy = []
    for pat, name in ((r"\\le(?![A-Za-z])", "\\le"), (r"\\ge(?![A-Za-z])", "\\ge"),
                      (r"\\dots", "\\dots")):
        if re.search(pat, stmt):
            legacy.append(name)
    if legacy:
        issues.append("公式可规范为站点稳定写法：" + "、".join(legacy))
    return issues


def _build_problem_update_payload(dto: dict, *, qid: str, title: str,
                                  statement: str) -> dict:
    """按 teacherHelper 口径拼 update 载荷：create 形状 + id，保留原测试数据与属性。"""
    knowledge = [int(x) for x in (dto.get("knowledge") or [])]
    subjects = [int(x) for x in (dto.get("subject") or [])]
    body = _build_problem_payload(
        qid=qid, title=title, statement=statement, labels={},
        creater=dto.get("creater") or "爱思创",
        test_case_id=dto.get("test_case_id"),
        test_case_info=dto.get("test_case_score"),
        time_limit=dto.get("time_limit") or 1000,
        memory_limit=dto.get("memory_limit") or 512,
        samples=_extract_samples(statement), knowledge=knowledge,
        subject=(subjects[0] if subjects else None))
    body["id"] = dto.get("id")
    body["_id"] = qid
    body["title"] = title
    for key in ("origin", "source", "difficultyDenchmarking", "difficultyRating",
                "isShowQuestion", "isShowScore"):
        if dto.get(key) not in (None, ""):
            body[key] = dto.get(key)
    body["knowledge"] = knowledge
    body["subject"] = subjects
    return body


def cmd_update_problem(args) -> int:
    """更新已发布编程题题面（默认只读 plan；--apply 才写站点并回读核对）。"""
    from asc_api import AscError
    statement = _read(Path(args.statement).expanduser())
    client = _client(args)
    qid = args.qid
    pid = args.problem_id
    dto = {}
    if pid:
        dto = client.get_problem_oj_dto(pid)
    if not dto:
        rec = _find_tiku(client, qid, "")
        if not rec:
            _json_out({"ok": False, "stage": "lookup",
                       "error": f"站点题库找不到题号 {qid}"})
            return 1
        pid = int(rec.get("id"))
        dto = client.get_problem_oj_dto(pid)
    if not dto:
        _json_out({"ok": False, "stage": "lookup",
                   "error": f"读取题目详情失败 id={pid}"})
        return 1
    qid = str(dto.get("_id") or dto.get("displayId") or qid)
    title = args.title or str(dto.get("title") or "")
    desc, inp, outp, prompt = _split_statement(statement)
    warnings = _statement_quality_issues(statement)
    plan = {
        "ok": not any("没有成对样例" in w for w in warnings),
        "mode": "apply" if args.apply else "plan",
        "qid": qid, "problem_id": pid, "title": title,
        "description_preview": desc[:160],
        "titlePrompt_preview": prompt[:240],
        "samples": len(_extract_samples(statement)),
        "test_case_id": dto.get("test_case_id"),
        "warnings": warnings,
    }
    if not args.apply:
        _json_out(plan)
        return 0 if plan["ok"] else 1
    body = _build_problem_update_payload(dto, qid=qid, title=title,
                                         statement=statement)
    try:
        client.update_problem(body)
    except AscError as e:
        _json_out({"ok": False, "stage": "update_problem", "error": str(e),
                   "hint": "update 需要管理员权限；请确认账号角色或重新登录"})
        return 1
    d2 = client.get_problem_oj_dto(pid) or {}
    errors = []
    if str(d2.get("title") or "") != title:
        errors.append("title 回读不一致")
    if d2.get("description") != desc:
        errors.append("description 回读不一致")
    if d2.get("input_description") != inp:
        errors.append("input_description 回读不一致")
    if d2.get("output_description") != outp:
        errors.append("output_description 回读不一致")
    if (d2.get("titlePrompt") or "") != prompt:
        errors.append("titlePrompt 回读不一致")
    if str(d2.get("test_case_id") or "") != str(dto.get("test_case_id") or ""):
        errors.append("test_case_id 被改变")
    verified = not errors and not any("没有成对样例" in w for w in warnings)
    receipt = {**plan, "ok": verified, "verified": verified, "errors": errors,
               "stage": "verified" if verified else "unverified",
               "readback": {"titlePrompt_has_data": "数据范围" in (d2.get("titlePrompt") or ""),
                             "samples": len(d2.get("samples") or [])}}
    if getattr(args, "out", None):
        _write(_receipt_path(args), json.dumps(receipt, ensure_ascii=False, indent=2))
    _json_out(receipt)
    return 0 if verified else 1


def cmd_upload_problem(args) -> int:
    stmt_p = Path(args.statement).expanduser()
    statement = _read(stmt_p)
    title = args.title or ""
    if not title:
        m_title = re.search(r"^#\s+(.+?)\s*$", statement, re.M)
        title = (m_title.group(1).strip() if m_title
                 else (stmt_p.parent.name or "GESP 编程题"))
    qid = (args.qid or "").strip()
    if not re.fullmatch(r"A\d{4,6}", qid):
        raise SystemExit("请用 --qid 指定站点题号（A + 4~6 位数字），例如 A9086")
    zip_p = Path(args.data_zip).expanduser()
    if not zip_p.is_file():
        raise SystemExit(f"数据包不存在：{zip_p}")
    samples = _extract_samples(statement)
    if not samples:
        raise SystemExit("题面里没有成对样例（站点建题 samples 必填）")
    client = _client(args)
    rec = _find_tiku(client, qid, title)
    # 同名/同题号查重
    d = client.question_page(title, page=1, page_size=20) or {}
    conflict = None
    for r in d.get("records") or []:
        if str(r.get("title") or "").strip() == title.strip():
            conflict = f"站点已有同名题目（{r.get('displayId') or r.get('_id')}）"
        if str(r.get("displayId") or r.get("_id") or "").strip() == qid:
            conflict = f"题号 {qid} 已被占用（{r.get('title')}）"
    if conflict:
        _json_out({"ok": False, "stage": "duplicate_check", "detail": conflict})
        return 1
    warnings = _statement_quality_issues(statement)
    role = str(getattr(client, "role", "") or "").lower()
    if role and role not in ("admin", "administrator", "superadmin"):
        warnings.append(
            f"当前凭据角色为 {role}；upload-problem 使用 /api/admin/test_case 与 "
            "/api/admin/problem，可能要求管理员权限。若 apply 失败请确认账号权限，"
            "或使用 teacherHelper 提交审核流。")
    plan = {"ok": True, "mode": "apply" if args.apply else "plan",
            "qid": qid, "title": title, "statement": str(stmt_p),
            "data_zip": str(zip_p), "samples": len(samples),
            "role": role,
            "time_limit_ms": int(args.time_limit or 1000),
            "memory_limit_mb": int(args.memory_limit or 256),
            "warnings": warnings}
    if not args.apply:
        _json_out(plan)
        return 0
    rpath = _receipt_path(args)
    receipt = _load_receipt(rpath)
    if receipt.get("problem_id") and receipt.get("stage") == "verified":
        receipt["already_done"] = True
        _json_out(receipt)
        return 0
    # 1) 上传测试用例
    from asc_api import AscError
    if not receipt.get("test_case_id"):
        try:
            resp = client.upload_test_case(f"{qid}.zip", zip_p.read_bytes()) or {}
        except AscError as e:
            _json_out({"ok": False, "stage": "upload_test_case", "error": str(e),
                       "hint": "该接口可能需要管理员权限；请确认账号角色，或先运行 "
                               "`python scripts/asc_api.py login` 切换账号后重试。"})
            return 1
        if not resp.get("id"):
            raise SystemExit(f"测试用例上传未返回 id：{resp}")
        receipt["test_case_id"] = resp["id"]
        receipt["test_case_info"] = resp.get("info") or []
        receipt["stage"] = "test_case_uploaded"
        _write(rpath, json.dumps(receipt, ensure_ascii=False, indent=2))
    # 2) 查标签 + 建题
    labels = client.problem_labels()
    kt = labels.get("knowledgeTwo")
    st = labels.get("subjects")
    knowledge = [int(args.knowledge_id)] if args.knowledge_id else []
    subject = int(args.subject_id) if args.subject_id else None
    if not knowledge:
        kid = _label_id_by_name(kt, "其他", ("knowledge", "name"))
        if kid is not None:
            knowledge = [kid]
    if subject is None:
        subject = _label_id_by_name(st, "其他", ("subjectId", "name"))
    body = _build_problem_payload(
        qid=qid, title=title, statement=statement, labels=labels,
        test_case_id=receipt["test_case_id"],
        test_case_info=receipt.get("test_case_info"),
        time_limit=args.time_limit or 1000, memory_limit=args.memory_limit or 256,
        samples=samples, knowledge=knowledge, subject=subject)
    try:
        resp = client.create_problem(body)
    except AscError as e:
        _json_out({"ok": False, "stage": "create_problem", "error": str(e),
                   "hint": "建题接口可能需要管理员权限；已上传的 test_case_id 已记录在 receipt，"
                           "请不要重复上传，确认权限后继续 apply 即可续跑。"})
        return 1
    problem_id = resp.get("id") if isinstance(resp, dict) else resp
    if not problem_id:
        raise SystemExit(f"建题未返回 id：{resp}")
    receipt.update({"problem_id": problem_id, "qid": qid, "title": title,
                    "stage": "problem_created"})
    _write(rpath, json.dumps(receipt, ensure_ascii=False, indent=2))
    # 3) 回读
    verified = False
    try:
        dto = client.get_problem_oj_dto(problem_id)
        verified = str(dto.get("title") or "").strip() == title
    except Exception:  # noqa: BLE001
        verified = False
    receipt["verified"] = verified
    receipt["stage"] = "verified" if verified else "created_unverified"
    _write(rpath, json.dumps(receipt, ensure_ascii=False, indent=2))
    _json_out({"ok": True, **receipt})
    return 0


def _meta_from_paper(parsed: dict, paper_md: str) -> dict:
    """从卷面标题/文件名/参数提取级别年月；优先显式参数。"""
    text = paper_md[:2000]
    m = re.search(r"GESP.*?([1-8])\s*级", text, re.I)
    level = int(m.group(1)) if m else None
    y = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", text)
    if not y:
        y = re.search(r"(?:^|[^\d])(2\d)\.(\d{1,2})", text)
        if y:
            year, month = 2000 + int(y.group(1)), int(y.group(2))
        else:
            year, month = None, None
    else:
        year, month = int(y.group(1)), int(y.group(2))
    return {"level": level, "year": year, "month": month}


def _html_question_list(parsed: dict, prefix: str) -> tuple[list[dict], list[str]]:
    out, notes = [], []
    n = 0
    for kind, rows, qtype, score in (
            ("single", parsed["single"], 1, 2),
            ("judge", parsed["judge"], 2, 2)):
        for q in rows:
            n += 1
            ans = str(q.get("answer") or "").strip()
            ans_idx = (ord(ans.upper()) - 65) if kind == "single" and ans.upper() in "ABCD" else None
            stem = str(q.get("stem") or "").strip()
            extra = "\n".join(q.get("stem_extra") or [])
            name_md = stem + ("\n\n" + extra if extra else "")
            qid = f"{prefix}{n:02d}"
            if kind == "judge":
                options = [{"optionTitle": "正确", "optionValue": "正确", "rightFlag": 0},
                           {"optionTitle": "错误", "optionValue": "错误", "rightFlag": 0}]
            else:
                options = [{"optionTitle": o["key"],
                            "optionValue": _md_to_site_html(o["text"]),
                            "rightFlag": 0} for o in q.get("options") or []]
            explain = str(q.get("explain") or "").strip()
            out.append({
                "questionId": qid, "questionTitle": qid, "type": kind,
                "questionName": _md_to_site_html(name_md),
                "questionOptionList": options,
                "questionAnswer": _md_to_site_html(ans + ("<br>" + explain if explain else "")),
                "answer": ans, "answerIndex": ans_idx,
                "questionTypeId": qtype, "score": score, "questionLabelList": [],
            })
    return out, notes


def cmd_upload_paper(args) -> int:
    md = _read(args.paper)
    parsed = parse_paper(md)
    v = validate_paper(md, "submit")
    if not v["ok"]:
        _json_out({"ok": False, "stage": "validate", "validation": v})
        return 1
    guess = _meta_from_paper(parsed, md)
    level = args.level or guess["level"]
    year = args.year or guess["year"]
    month = args.month or guess["month"]
    kind = args.kind or "真题"
    if not (level and year and month):
        raise SystemExit("请指定 --level --year --month（卷面标题里没有解析出）")
    exam_name = args.exam_name or f"GESP_{year}_{month}_{level}_{kind}"
    # 编程题引用：显式 --ref T1=A1234,T2=A1235，或卷面元数据里的 OJ 题号
    refs: list[dict] = []
    ref_arg = args.ref or ""
    if ref_arg:
        for part in re.split(r"[,，]\s*", ref_arg.strip()):
            if "=" not in part:
                raise SystemExit(f"--ref 格式应为 T1=A1234,T2=A1235；收到 {part!r}")
            k, did = part.split("=", 1)
            refs.append({"idx": int(re.sub(r"\D", "", k) or len(refs) + 1),
                         "display_id": did.strip(), "title": "", "score": 25})
    else:
        for p in parsed["code"]:
            meta = p.get("meta", {})
            refs.append({"idx": p["index"],
                         "display_id": (meta.get("爱思创OJ题号") or "").strip(),
                         "title": meta.get("试题名称") or "",
                         "score": 25})
    client = _client(args)
    # 干跑：查齐编程题
    missing, program_items = [], []
    for i, ref in enumerate(refs, 1):
        did = ref["display_id"]
        if did in ("", "待确认", "未公布", "待定"):
            missing.append(f"T{ref['idx']}（缺 OJ 题号）"); continue
        rec = _find_tiku(client, did, ref.get("title", ""))
        if not rec:
            missing.append(f"{did} {ref.get('title', '')}".strip()); continue
        program_items.append({**rec, "showIndex": i, "questionScore": ref["score"]})
    if missing:
        _json_out({"ok": False, "stage": "program_preflight",
                   "detail": "站点题库查不到编程题：" + "、".join(missing)})
        return 1
    prefix = ("GZ" if kind == "真题" else "G") + f"{int(level)}{int(year):04d}{int(month):02d}"
    qlist, _ = _html_question_list(parsed, prefix)
    # 同名预检
    dup = None
    try:
        for ex in client.all_exams():
            if str(ex.get("examName") or "").strip() == exam_name:
                dup = ex
                break
    except Exception:  # noqa: BLE001
        pass
    plan = {"ok": True, "mode": "apply" if args.apply else "plan",
            "exam_name": exam_name, "level": int(level), "year": int(year),
            "month": int(month), "kind": kind, "single": len(parsed["single"]),
            "judge": len(parsed["judge"]), "questions": len(qlist),
            "programs": [{"display_id": r["display_id"], "title": r.get("title", "")}
                         for r in refs],
            "existing_same_name": dup}
    if dup and not args.allow_duplicate:
        plan.update({"ok": False, "stage": "duplicate_check",
                     "detail": f"已存在同名考试 id={dup.get('id')}；确认新建请加 --allow-duplicate"})
        _json_out(plan); return 1
    if not args.apply:
        _json_out(plan); return 0
    rpath = _receipt_path(args)
    receipt = _load_receipt(rpath)
    exam_id = receipt.get("exam_id")
    if exam_id and receipt.get("stage") == "verified":
        receipt["already_done"] = True
        _json_out(receipt); return 0
    if not exam_id:
        codes = client.gesp_label_codes()
        def lab(code, name):
            for it in codes.get(code) or []:
                if str(it.get("labelName") or "") == name:
                    return str(it.get("id"))
            return ""
        cn = "一二三四五六七八"[int(level) - 1]
        level_s = lab("gesp_level", f"GESP{cn}级")
        years_s = lab("past_year", f"{year}真题") if kind == "真题" else ""
        mock_s = lab("model_year", f"{year}年模考题") if kind != "真题" else ""
        resp = client.exam_add({
            "examName": exam_name, "examPassword": "",
            "startTime": None, "submitTime": "20", "endTime": None,
            "examTime": "120", "examRemark": f"ascHelper 上传 {exam_name}",
            "examTimeLimit": 1, "gespLevel": level_s, "yearsExam": years_s,
            "mockExams": mock_s, "showFlag": 1,
        })
        exam_id = resp.get("id") if isinstance(resp, dict) else resp
        if not exam_id:
            raise SystemExit(f"建考试未返回 id：{resp}")
        receipt.update({"exam_id": exam_id, "stage": "exam_created"})
        _write(rpath, json.dumps(receipt, ensure_ascii=False, indent=2))
    if qlist and receipt.get("stage") in ("exam_created", ""):
        client.exam_ques_add(exam_id, qlist)
        receipt["stage"] = "questions_submitted"
        _write(rpath, json.dumps(receipt, ensure_ascii=False, indent=2))
    if program_items and receipt.get("stage") in ("exam_created", "questions_submitted"):
        client.exam_program_add(exam_id, program_items)
        receipt["stage"] = "programs_attached"
        _write(rpath, json.dumps(receipt, ensure_ascii=False, indent=2))
    info = client.exam_info(exam_id)
    got_q = info.get("questionList") or []
    listed = client.exam_program_list(exam_id)
    got_dids = {str(x.get("displayId") or x.get("_id") or "").strip()
                for x in (listed.get("questionTypeList") or [])}
    expected_dids = {r["display_id"] for r in refs}
    verified = len(got_q) == len(qlist) and expected_dids <= got_dids
    receipt.update({"stage": "verified" if verified else "unverified",
                    "verified": verified, "exam_id": exam_id,
                    "exam_name": info.get("examName") or exam_name,
                    "readback_questions": len(got_q),
                    "readback_programs": sorted(got_dids),
                    "total_score": info.get("totalScore")})
    _write(rpath, json.dumps(receipt, ensure_ascii=False, indent=2))
    _json_out({"ok": verified, **receipt})
    return 0 if verified else 1


# ================================================================ 环境自检 / 配置

def doctor_checks() -> dict:
    """检查其他用户首次使用的关键依赖；只读，不输出任何密钥明文。"""
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str, hint: str = "",
            level: str = "critical"):
        checks.append({"name": name, "ok": bool(ok), "level": level,
                       "detail": detail, "hint": "" if ok else hint})

    add("python", sys.version_info >= (3, 9),
        f"Python {sys.version.split()[0]}", "需要 Python 3.9+")
    cfg_path = GESP_CONFIG.expanduser()
    cfg = _load_gesp_config()
    if cfg_path.is_file():
        add("config", True, str(cfg_path), "", "warn")
    else:
        add("config", False, f"个人配置不存在：{cfg_path}（可使用 setup 创建）",
            "python scripts/gesp.py setup --ocr-key-file <令牌文件> --dmh <DataMaker路径>",
            "warn")
    # asc 登录凭据（不显示 token）
    try:
        import asc_api
        auth = asc_api.load_auth()
        add("asc_auth", True,
            f"已找到登录凭据（role={auth.get('role') or '?'}, id={auth.get('id') or '?'}）",
            "", "critical")
    except Exception as e:  # noqa: BLE001
        add("asc_auth", False, str(e),
            "运行 `python scripts/asc_api.py login` 在本机登录页登录爱思创", "critical")
    # OCR 配置
    try:
        dummy = type("Args", (), {"ocr_key_file": None, "api_key_dir": None,
                                  "ocr_base_url": None, "ocr_model": None})()
        ocr_cfg = resolve_ocr_config(dummy)
        add("ocr", True,
            f"{ocr_cfg['base_url']} model={ocr_cfg['model']} "
            f"key={ocr_cfg['key_source']}",
            "", "critical")
    except Exception as e:  # noqa: BLE001
        add("ocr", False, str(e),
            "运行 `python scripts/gesp.py setup --ocr-key-file <PP飞桨令牌文件>` "
            "或设置 GESP_OCR_API_KEY", "critical")
    # 本机工具
    for cmd, min_level, hint in (
            ("typst", "critical", "安装 typst（https://typst.app/）并加入 PATH，用于导出 PDF"),
            ("g++", "critical", "安装支持 C++17 的 g++，用于参考程序样例门禁"),
            ("pdftoppm", "warn", "仅旧 OpenAI OCR 通道需要 poppler 的 pdftoppm；官方 Job API 不需要")):
        found = shutil.which(cmd)
        add(cmd, bool(found), found or f"未找到 {cmd}", hint, min_level)
    # DataMakerHelper
    dmh_hint = cfg.get("dmh") or os.environ.get("DATAMAKER_HOME")
    if dmh_hint:
        dmh = Path(dmh_hint).expanduser()
    else:
        sibling = Path(__file__).resolve().parents[2] / "DataMakerHelper"
        dmh = sibling if sibling.is_dir() else Path("")
    dmh_ok = bool(dmh and (dmh / "backend" / "core" / "llm.py").is_file())
    add("datamaker", dmh_ok,
        str(dmh) if dmh_ok else f"未找到 DataMakerHelper（当前：{dmh or '未配置'}）",
        "克隆 DataMakerHelper 后运行 setup --dmh <路径>，或设置 DATAMAKER_HOME",
        "critical")
    # 站点富文本转换可选增强依赖（无依赖时有内置 fallback）
    import importlib.util
    has_md = bool(importlib.util.find_spec("markdown_it"))
    has_l2m = bool(importlib.util.find_spec("latex2mathml"))
    add("site_html_deps", has_md and has_l2m,
        f"markdown_it={'有' if has_md else '无'}, latex2mathml={'有' if has_l2m else '无'}"
        "（缺失时使用内置 fallback，仍可发布）",
        "可选安装：pip install markdown-it-py latex2mathml", "warn")
    # 中文字体（有 fc-list 才检查，缺字体只警告）
    if shutil.which("fc-list"):
        try:
            out = subprocess.run(["fc-list", ":lang=zh", "family"],
                                 capture_output=True, text=True, timeout=20).stdout
            cjk = bool(out.strip())
            add("cjk_font", cjk,
                "系统已安装中文字体" if cjk else "未发现中文字体，Typst PDF 可能缺字",
                "安装 Noto Sans/Serif CJK SC 或 LXGW WenKai 等中文字体", "warn")
        except Exception:  # noqa: BLE001
            add("cjk_font", False, "无法运行 fc-list 检查中文字体",
                "确保系统已有中文字体", "warn")
    else:
        add("cjk_font", True, "未找到 fc-list，跳过字体自动检查",
            "若 Typst PDF 中文缺字请安装中文字体", "warn")
    critical_failed = [c for c in checks if not c["ok"] and c["level"] == "critical"]
    return {"ok": not critical_failed, "config_path": str(cfg_path),
            "checks": checks, "critical_failed": [c["name"] for c in critical_failed],
            "next": "全部关键检查通过后可开始 GESP 流程；有失败项按 hint 修复后重跑 doctor"}


def cmd_doctor(args) -> int:
    result = doctor_checks()
    _json_out(result)
    return 0 if result["ok"] else 1


def cmd_setup(args) -> int:
    cfg = _load_gesp_config()
    updates = {}
    if args.ocr_key_file:
        kp = Path(args.ocr_key_file).expanduser()
        if not kp.is_file():
            raise SystemExit(f"令牌文件不存在：{kp}")
        updates["ocr_key_file"] = str(kp.resolve())
        cfg.pop("ocr_api_key", None)  # 优先引用文件，不把明文密钥复制进配置
    if args.ocr_base_url:
        updates["ocr_base_url"] = args.ocr_base_url
    if args.ocr_model:
        updates["ocr_model"] = args.ocr_model
    if args.api_key_dir:
        ad = Path(args.api_key_dir).expanduser()
        updates["api_key_dir"] = str(ad.resolve())
    if args.dmh:
        dmh = Path(args.dmh).expanduser()
        if not (dmh / "backend" / "core" / "llm.py").is_file():
            raise SystemExit(f"不像 DataMakerHelper 仓库（缺 backend/core/llm.py）：{dmh}")
        updates["dmh"] = str(dmh.resolve())
    cfg.update(updates)
    cfg_path = GESP_CONFIG.expanduser()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    try:
        os.chmod(cfg_path, 0o600)
    except OSError:
        pass
    safe_view = {k: ("<已保存>" if "key" in k and "file" not in k else v)
                 for k, v in cfg.items()}
    _json_out({"ok": True, "config": str(cfg_path), "saved": safe_view,
               "next": "运行 `python scripts/gesp.py doctor` 检查环境"})
    return 0


# ================================================================ CLI

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="GESP 真题解析全流程（asc-teacher-helper 功能 4）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", help="首次使用环境自检（只读，不显示密钥）")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("setup", help="写入个人配置（令牌文件路径/DataMaker 路径等）")
    p.add_argument("--ocr-key-file", default=None, help="PaddleOCR 令牌文件路径（推荐）")
    p.add_argument("--ocr-base-url", default=None)
    p.add_argument("--ocr-model", default=None)
    p.add_argument("--api-key-dir", default=None)
    p.add_argument("--dmh", default=None, help="DataMakerHelper 仓库路径")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("download", help="从官方站点列出/下载真题 PDF")
    p.add_argument("--year", type=int)
    p.add_argument("--month", type=int)
    p.add_argument("--level", type=int, choices=range(1, 9))
    p.add_argument("--language", default="C++")
    p.add_argument("--out", help="下载保存目录（配合 --apply）")
    p.add_argument("--apply", action="store_true", help="实际下载；默认只列出")
    p.add_argument("--force", action="store_true")
    p.add_argument("--index-url", default=None)
    p.set_defaults(func=cmd_download)

    p = sub.add_parser("ocr", help="用 PaddleOCR-VL 逐页解析 PDF")
    p.add_argument("--pdf", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--ocr-base-url", default=None)
    p.add_argument("--ocr-model", default=None)
    p.add_argument("--ocr-key-file", default=None)
    p.add_argument("--api-key-dir", default=None)
    p.add_argument("--ocr-backend", choices=("auto", "paddleocr", "openai"),
                   default="auto", help="auto=按 base_url 判断；默认官方 PaddleOCR-VL Job API")
    p.add_argument("--dpi", type=int, default=160, help="仅 openai 兼容通道使用")
    p.add_argument("--pages", type=int, default=0, help="只保留前 N 页（调试）")
    p.add_argument("--timeout", type=float, default=900,
                   help="官方 Job API 轮询超时秒数（默认 900）")
    p.add_argument("--poll-interval", type=float, default=5.0)
    p.add_argument("--resume-job", default=None, help="继续轮询已有 jobId")
    p.add_argument("--doc-orientation", action="store_true")
    p.add_argument("--doc-unwarping", action="store_true")
    p.add_argument("--chart-recognition", action="store_true")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_ocr)

    p = sub.add_parser("normalize", help="规整 OCR 原文为 GESP 卷面 Markdown")
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--mode", choices=("draft", "submit"), default="draft")
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("validate", help="校验卷面格式/题量/答案/解析")
    p.add_argument("--paper", required=True)
    p.add_argument("--mode", choices=("draft", "submit"), default="draft")
    p.add_argument("--out", default=None)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("analysis-check", help="解析质量门禁（答案/解析/参考程序样例）")
    p.add_argument("--paper", required=True)
    p.add_argument("--compile", action="store_true", help="编译并跑编程题参考程序样例")
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_analysis_check)

    p = sub.add_parser("typst", help="生成 analysis.typ 并导出 PDF")
    p.add_argument("--paper", required=True)
    p.add_argument("--out", required=True, help="输出 analysis.typ")
    p.add_argument("--pdf", default=None)
    p.add_argument("--course", default="CCF 编程能力等级认证")
    p.add_argument("--title", default="C++ GESP 真题 · 解析")
    p.add_argument("--date", default="")
    p.add_argument("--level", type=int)
    p.add_argument("--year", type=int)
    p.add_argument("--month", type=int)
    p.add_argument("--no-compile", action="store_true")
    p.set_defaults(func=cmd_typst)

    p = sub.add_parser("data-prepare", help="为卷面某道编程题准备 DataMaker 工作区")
    p.add_argument("--paper", required=True)
    p.add_argument("--problem", type=int, required=True)
    p.add_argument("--code", required=True, help="DataMaker slug / OJ 题号")
    p.add_argument("--out", required=True)
    p.add_argument("--time-limit", type=int, default=1000)
    p.add_argument("--special-judge", action="store_true")
    p.add_argument("--dmh", default=None)
    p.set_defaults(func=cmd_data_prepare)

    p = sub.add_parser("data-check", help="本地验证 DataMaker 源码并打包")
    p.add_argument("--code", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--dmh", default=None)
    p.add_argument("--package", action="store_true")
    p.set_defaults(func=cmd_data_check)

    p = sub.add_parser("data-package", help="把测试数据压成站点根级扁平 zip")
    p.add_argument("--src", nargs="?", default="", help="DataMaker 工作区/目录/zip")
    p.add_argument("--workspace", default=None)
    p.add_argument("--out", required=True, help="输出 <题号>_data.zip")
    p.add_argument("--statement", default=None)
    p.add_argument("--code", default=None)
    p.add_argument("--qid", default=None)
    p.add_argument("--title", default=None)
    p.add_argument("--time-limit", type=int, default=1000)
    p.add_argument("--memory-limit", type=int, default=256)
    p.set_defaults(func=cmd_data_package)

    p = sub.add_parser("site-check", help="检查题库里是否已有对应编程题")
    p.add_argument("--paper", required=True)
    p.add_argument("--level", type=int, default=None)
    p.add_argument("--year", type=int, default=None)
    p.add_argument("--month", type=int, default=None)
    p.add_argument("--base-url", default=None)
    p.set_defaults(func=cmd_site_check)

    p = sub.add_parser("upload-problem", help="上传编程题（默认只读 plan，--apply 写入）")
    p.add_argument("--statement", required=True)
    p.add_argument("--data-zip", required=True)
    p.add_argument("--qid", required=True, help="用户指定的爱思创 OJ 题号，如 A9086")
    p.add_argument("--title", default=None)
    p.add_argument("--time-limit", type=int, default=1000)
    p.add_argument("--memory-limit", type=int, default=256)
    p.add_argument("--knowledge-id", type=int, default=None)
    p.add_argument("--subject-id", type=int, default=None)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--out", default=".")
    p.add_argument("--receipt", default=None)
    p.add_argument("--base-url", default=None)
    p.set_defaults(func=cmd_upload_problem)

    p = sub.add_parser("update-problem", help="更新已发布编程题题面（默认只读 plan，--apply 写入）")
    p.add_argument("--qid", required=True, help="爱思创 OJ 题号，如 A3061")
    p.add_argument("--problem-id", type=int, default=None, help="内部 id（可省略，按题号查）")
    p.add_argument("--statement", required=True, help="修正后的题面 md 文件")
    p.add_argument("--title", default=None, help="不传则保留站点原题名")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--out", default=".")
    p.add_argument("--receipt", default=None)
    p.add_argument("--base-url", default=None)
    p.set_defaults(func=cmd_update_problem)

    p = sub.add_parser("upload-paper", help="上传整套 GESP 试卷（默认只读 plan，--apply 写入）")
    p.add_argument("--paper", required=True)
    p.add_argument("--exam-name", default=None)
    p.add_argument("--level", type=int, default=None)
    p.add_argument("--year", type=int, default=None)
    p.add_argument("--month", type=int, default=None)
    p.add_argument("--kind", choices=("真题", "模拟题"), default="真题")
    p.add_argument("--ref", default=None, help="T1=A9086,T2=A9087")
    p.add_argument("--allow-duplicate", action="store_true")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--out", default=".")
    p.add_argument("--receipt", default=None)
    p.add_argument("--base-url", default=None)
    p.set_defaults(func=cmd_upload_paper)

    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except Exception as exc:  # noqa: BLE001
        try:
            from asc_api import AscError, AscAuthError
        except Exception:  # noqa: BLE001
            raise
        if isinstance(exc, AscAuthError):
            _json_out({"ok": False, "code": "AUTH_REQUIRED", "error": str(exc),
                       "hint": "运行 `python scripts/asc_api.py login` 在本机登录页登录爱思创"})
            return 1
        if isinstance(exc, AscError):
            _json_out({"ok": False, "error": str(exc),
                       "hint": "若为 Token 失效请重新运行 `python scripts/asc_api.py login`；"
                               "若为无权限请确认账号角色"})
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
