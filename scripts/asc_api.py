#!/usr/bin/env python3
"""爱思创（https://www.aisichuang.net/tiku）教师端最小 API 客户端。

只依赖 Python 标准库。所有对爱思创的出站请求都应经过这里（默认节流 0.15s，
与 teacherHelper / docs/endpoints.md §7 的约定一致）。

鉴权来源（优先级从高到低）：
  1. 环境变量 ASC_AUTH_JSON —— JSON 字符串，或指向 JSON 文件的路径。支持两种键名：
       四头形态：satoken / X-CSRFToken / csrftoken / sessionid
       短名形态：token / csrf / sid（可另带 role / id）
  2. 默认凭据文件 ~/.config/asc-helper/auth.json（`login` 子命令写入，权限 600）
  3. 都没有 → 运行 `python scripts/asc_api.py login` 打开本机浏览器登录页

用法：
  python scripts/asc_api.py login                  # 本机浏览器登录页（推荐）
  python scripts/asc_api.py login --phone 138...   # 终端隐藏输入密码
  python scripts/asc_api.py whoami
"""

from __future__ import annotations

import argparse
import getpass
import html
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

DEFAULT_BASE = "https://www.aisichuang.net/tiku"
DEFAULT_AUTH_PATH = Path(
    os.environ.get("ASC_AUTH_FILE")
    or (Path.home() / ".config" / "asc-helper" / "auth.json")
)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
REFERER = "https://www.aisichuang.net/"


class AscError(RuntimeError):
    """站点业务失败（code != 200）或网络/响应异常。"""

    def __init__(self, message: str, code=None):
        super().__init__(message)
        self.code = code


class AscAuthError(AscError):
    """登录失效 / 未登录 —— 需要重新登录，不是普通业务失败。"""


def _looks_like_auth_error(msg: str) -> bool:
    t = str(msg or "")
    if "未能读取到有效Token" in t or "Token无效" in t:
        return True
    low = t.lower()
    return "token" in low and ("无效" in t or "过期" in t)


def normalize_auth(raw: dict) -> dict:
    """把各种登录凭据形态归一成 {satoken, sessionid, csrftoken, X-CSRFToken, role, id}。"""
    if not isinstance(raw, dict):
        raise AscAuthError("登录凭据必须是 JSON 对象")
    token = raw.get("satoken") or raw.get("tokenValue") or raw.get("token") or ""
    sid = raw.get("sessionid") or raw.get("sid") or ""
    csrf = raw.get("csrftoken") or raw.get("X-CSRFToken") or raw.get("csrf") or ""
    if not str(token).strip():
        raise AscAuthError("登录凭据里没有 satoken/token/tokenValue")
    out = {
        "satoken": str(token).strip(),
        "sessionid": str(sid or "").strip(),
        "csrftoken": str(csrf or "").strip(),
        "X-CSRFToken": str(csrf or "").strip(),
    }
    role = raw.get("role") or os.environ.get("ASC_ROLE")
    uid = raw.get("id") or raw.get("userId") or raw.get("user_id") or os.environ.get("ASC_USER_ID")
    if role:
        out["role"] = str(role)
    if uid not in (None, ""):
        try:
            out["id"] = int(uid)
        except (TypeError, ValueError):
            out["id"] = uid
    return out


def load_auth() -> dict:
    """按 ASC_AUTH_JSON → ~/.config/asc-helper/auth.json 的顺序加载凭据。"""
    raw = None
    env = os.environ.get("ASC_AUTH_JSON")
    if env:
        text = env.strip()
        if text.startswith("{"):
            try:
                raw = json.loads(text)
            except ValueError:
                raise AscAuthError(
                    "ASC_AUTH_JSON 不是有效的 JSON，请重新登录或修正环境变量。"
                ) from None
        else:
            p = Path(text).expanduser()
            if not p.exists():
                raise AscAuthError(f"ASC_AUTH_JSON 指定的文件不存在：{p}")
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise AscAuthError(
                    f"ASC_AUTH_JSON 指定的文件无法读取或不是有效 JSON：{p}"
                ) from None
    elif DEFAULT_AUTH_PATH.exists():
        try:
            raw = json.loads(DEFAULT_AUTH_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise AscAuthError(
                f"登录凭据文件无法读取或已损坏：{DEFAULT_AUTH_PATH}。"
                "请运行 `python scripts/asc_api.py login` 重新登录。"
            ) from None
    if raw is None:
        raise AscAuthError(
            "没有找到爱思创登录凭据。请运行 `python scripts/asc_api.py login`，"
            "在弹出的本机登录页输入手机号和密码；或设置环境变量 ASC_AUTH_JSON。"
        )
    return normalize_auth(raw)


def needs_first_login() -> bool:
    """是否完全没有凭据来源（首次使用，可自动打开登录页）。"""
    return not (os.environ.get("ASC_AUTH_JSON") or DEFAULT_AUTH_PATH.exists())


def save_auth(auth: dict) -> Path:
    auth = normalize_auth(auth)
    path = DEFAULT_AUTH_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    path.write_text(json.dumps(auth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


class AscClient:
    """爱思创教师侧接口客户端（只读 + 布置班测/作业用到的写接口）。"""

    def __init__(self, auth: dict | None = None, base_url: str | None = None,
                 throttle: float = 0.15, timeout: float = 30.0,
                 anonymous: bool = False):
        if anonymous:
            self.auth = {"satoken": "", "sessionid": "",
                         "csrftoken": "", "X-CSRFToken": ""}
        elif auth is not None:
            self.auth = normalize_auth(auth)
        else:
            self.auth = load_auth()
        self.base_url = (base_url or os.environ.get("ASC_BASE_URL") or DEFAULT_BASE).rstrip("/")
        self.throttle = float(throttle)
        self.timeout = float(timeout)
        self._last = 0.0
        self.role = str(self.auth.get("role") or "teacher")
        self.user_id = int(self.auth.get("id") or 0)

    # ---------- HTTP ----------

    def _polite(self) -> None:
        now = time.monotonic()
        wait = self._last + self.throttle - now
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def _headers(self, extra: dict | None = None, no_auth: bool = False) -> dict:
        h = {"User-Agent": UA, "Referer": REFERER,
             "Accept": "application/json, text/plain, */*"}
        if not no_auth:
            for k in ("satoken", "sessionid", "csrftoken", "X-CSRFToken"):
                if self.auth.get(k):
                    h[k] = str(self.auth[k])
        if extra:
            h.update(extra)
        return h

    def _handle_text(self, text: str, raw: bool):
        if raw:
            return text
        try:
            payload = json.loads(text)
        except ValueError:
            raise AscError(f"响应不是 JSON（前 200 字）：{text[:200]!r}") from None
        code = payload.get("code")
        if str(code) != "200":
            msg = str(payload.get("msg") or f"请求失败(code={code})")
            if _looks_like_auth_error(msg):
                raise AscAuthError(msg)
            raise AscError(msg, code=code)
        return payload.get("data")

    def _request(self, method: str, path: str, params: dict | None = None,
                 body=None, raw: bool = False, extra_headers: dict | None = None,
                 no_auth: bool = False):
        url = self.base_url + path
        if params:
            qs = urllib.parse.urlencode(
                {k: ("" if v is None else v) for k, v in params.items()})
            if qs:
                url += ("&" if "?" in url else "?") + qs
        headers = self._headers(extra_headers, no_auth=no_auth)
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers.setdefault("Content-Type", "application/json;charset=UTF-8")
        self._polite()
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                text = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace") if e.fp else ""
            if not text.strip():
                raise AscError(f"HTTP {e.code} {e.reason}", code=e.code) from None
            try:
                return self._handle_text(text, raw)
            except AscError:
                raise
            except Exception:
                raise AscError(f"HTTP {e.code} {e.reason}", code=e.code) from None
        except urllib.error.URLError as e:
            raise AscError(f"网络错误：{e.reason}") from None
        return self._handle_text(text, raw)

    def _post_multipart(self, path: str, fields: dict | None = None,
                        files: dict | None = None, raw: bool = True):
        """POST multipart/form-data（测试数据 zip / 图片上传用）。"""
        boundary = "----AscHelperBoundary" + secrets.token_hex(12)
        chunks: list[bytes] = []
        for k, v in (fields or {}).items():
            chunks.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n"
                f"{v}\r\n".encode("utf-8"))
        for field, spec in (files or {}).items():
            filename, content, ctype = spec
            chunks.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
                f"filename=\"{filename}\"\r\nContent-Type: {ctype}\r\n\r\n".encode("utf-8"))
            chunks.append(content if isinstance(content, bytes) else str(content).encode())
            chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode("ascii"))
        body = b"".join(chunks)
        headers = self._headers({"Content-Type": f"multipart/form-data; boundary={boundary}"})
        url = self.base_url + path
        self._polite()
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=max(self.timeout, 120.0)) as resp:
                text = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace") if e.fp else ""
            if not text.strip():
                raise AscError(f"HTTP {e.code} {e.reason}", code=e.code) from None
        except urllib.error.URLError as e:
            raise AscError(f"网络错误：{e.reason}") from None
        return self._handle_text(text, raw)

    def _get(self, path: str, params: dict | None = None):
        return self._request("GET", path, params=params)

    def _post(self, path: str, body=None):
        return self._request("POST", path, body=body)

    # ---------- 登录 ----------

    def login(self, phone: str, password: str, save: bool = True) -> dict:
        prof = self._request("GET", "/api/profile", no_auth=True) or {}
        csrf = str(prof.get("csrftoken") or "")
        data = self._request(
            "POST", "/login/loginByPassword",
            body={"phone": phone, "password": password},
            extra_headers={"X-CSRFToken": csrf, "csrftoken": csrf},
            no_auth=True,
        ) or {}
        token = ((data.get("tokenInfo") or {}).get("tokenValue")
                 or data.get("tokenValue") or data.get("satoken") or "")
        if not token:
            raise AscError("登录响应缺少 tokenValue（账号密码不正确或被要求人机验证）")
        auth = normalize_auth({
            "satoken": token,
            "sessionid": data.get("sessionid") or "",
            "csrftoken": data.get("csrftoken") or csrf,
            "role": data.get("role"),
            "id": data.get("id") or data.get("userId"),
        })
        self.auth = auth
        self.role = str(auth.get("role") or "teacher")
        self.user_id = int(auth.get("id") or 0)
        if save:
            save_auth(auth)
        return {"role": self.role, "id": self.user_id}

    # ---------- 班级 ----------

    def get_classes(self, page: int = 1, page_size: int = 50, search: str = "") -> dict:
        return self._get("/classroomAdmin/getClass",
                         {"page": page, "pageSize": page_size, "search": search}) or {}

    def all_classes(self, search: str = "", page_size: int = 50,
                    max_pages: int = 120) -> list[dict]:
        """翻完班级列表（pageSize ≤ 50，见接口文档 §7）。"""
        out: list[dict] = []
        total = None
        for page in range(1, max_pages + 1):
            d = self.get_classes(page, page_size, search)
            recs = d.get("records") or []
            out.extend(recs)
            if d.get("total") is not None:
                total = d.get("total")
            if not recs or len(recs) < page_size:
                break
            if total is not None and len(out) >= int(total):
                break
        return out

    def get_classroom(self, class_id: int) -> dict:
        return self._get("/classroomTeacher/getByRoomId",
                         {"classId": class_id}) or {}

    def class_members(self, class_id: int):
        return self._get("/stundent/ClassMembers", {"classId": class_id})

    # ---------- 课堂练习与测试 / 家庭作业（读） ----------

    def get_all_test(self, class_id: int, student_id: int | None = None,
                     page: int = 1, page_size: int = 50) -> dict:
        sid = self.user_id if student_id is None else student_id
        return self._get("/student/getAllTest", {
            "studentId": sid, "classId": class_id,
            "page": page, "pageSize": page_size,
        }) or {}

    def all_tests(self, class_id: int, student_id: int | None = None) -> list[dict]:
        out: list[dict] = []
        page = 1
        while page <= 40:
            d = self.get_all_test(class_id, student_id, page, 50)
            recs = d.get("list") or []
            out.extend(recs)
            if not recs or len(recs) < 50:
                break
            if d.get("total") is not None and len(out) >= int(d["total"]):
                break
            page += 1
        return out

    def get_all_work(self, class_id: int, student_id: int | None = None,
                     page: int = 1, page_size: int = 50) -> dict:
        sid = self.user_id if student_id is None else student_id
        return self._get("/student/getAllWork", {
            "studentId": sid, "classId": class_id,
            "page": page, "pageSize": page_size,
        }) or {}

    def all_works(self, class_id: int, student_id: int | None = None) -> list[dict]:
        out: list[dict] = []
        page = 1
        while page <= 40:
            d = self.get_all_work(class_id, student_id, page, 50)
            recs = d.get("list") or []
            out.extend(recs)
            if not recs or len(recs) < 50:
                break
            if d.get("total") is not None and len(out) >= int(d["total"]):
                break
            page += 1
        return out

    def get_test_list(self, user_id: int, test_id: int):
        return self._get("/student/getTestList",
                         {"userId": user_id, "testId": test_id})

    def get_work_list(self, user_id: int, work_id: int):
        return self._get("/student/getWorkList",
                         {"userId": user_id, "workId": work_id})

    # ---------- 班测 / 作业：教师侧详情与题目 ----------

    def get_test_detail_by_id(self, test_id: int) -> dict:
        """`GET /test/getTestDetailById?testId=` —— 班测基本信息回显。"""
        return self._get("/test/getTestDetailById", {"testId": test_id}) or {}

    def get_test_questions(self, test_id: int) -> list:
        """`GET /teacher/getClassTestList?testId=` —— 班测已挂题目列表。

        （2026-12-25 只读实测：带 testId 返回 [{score,topicId,topicName,id,quesTypeId}]）
        """
        return self._get("/teacher/getClassTestList", {"testId": test_id}) or []

    def get_work_detail(self, work_id: int) -> dict:
        """`GET /workTeacher/updateWorkById?workId=` —— 作业基本信息回显。"""
        return self._get("/workTeacher/updateWorkById", {"workId": work_id}) or {}

    def get_work_questions(self, work_id: int) -> list:
        """`GET /workTeacher/workAllTopic?workId=` —— 作业已挂题目列表。"""
        return self._get("/workTeacher/workAllTopic", {"workId": work_id}) or []

    # ---------- 题库 ----------

    def question_page(self, title: str = "", page: int = 1, page_size: int = 10) -> dict:
        """`POST /questionTk/getPage` —— 按题号/题名查题库（模糊）。

        载荷照 teacherHelper 的 AscOJ.question_tk_page（已验证）。
        """
        return self._post("/questionTk/getPage", {
            "page": page, "pageSize": page_size, "title": title,
            "role": self.role or "teacher", "userId": self.user_id or 0,
            "difficultyDenchmarking": None, "difficultyRating": 0,
            "knowledgeId": "", "origin": "", "level": 0,
            "ruleType": "", "course": "",
        }) or {}

    # ---------- GESP 题库 / 组卷（teacherHelper 实测口径，见 references/gesp-analysis.md） ----------

    def gesp_label_codes(self) -> dict:
        return self._get("/gesp/student/getListLabelCode", params={
            "code": "gesp_level,past_year,model_year"}) or {}

    def exam_add(self, payload: dict) -> dict:
        return self._post("/gesp/teacher/examAdd", payload) or {}

    def exam_info(self, exam_id: int) -> dict:
        return self._get("/gesp/teacher/examInfo", {"examId": exam_id}) or {}

    def exam_ques_add(self, exam_id: int, question_list: list):
        return self._post("/gesp/teacher/addExamQues",
                          {"id": exam_id, "questionList": question_list})

    def exam_program_add(self, exam_id: int, question_type_list: list):
        return self._post("/gesp/teacher/addExamProgramItem",
                          {"id": exam_id, "questionTypeList": question_type_list})

    def exam_program_list(self, exam_id: int) -> dict:
        return self._get("/gesp/teacher/listExamProgramItem",
                         {"examId": exam_id}) or {}

    def exam_list(self, page: int = 1, page_size: int = 50) -> dict:
        return self._post("/gesp/teacher/examList",
                          {"page": page, "pageSize": page_size}) or {}

    def all_exams(self, page_size: int = 50) -> list[dict]:
        out: list[dict] = []
        for page in range(1, 30):
            d = self.exam_list(page, page_size) or {}
            recs = d.get("list") or d.get("records") or []
            out.extend(recs)
            if not recs or len(recs) < page_size:
                break
        return out

    def problem_labels(self) -> dict:
        out: dict = {}
        try:
            tk = self._get("/lable/TkChooseQuestion") or {}
        except AscError:
            tk = {}
        try:
            dl = self._get("/difficulty/getDifficultyList") or {}
        except AscError:
            dl = {}
        out["knowledgeTwo"] = tk.get("knowledgeTwo")
        out["subjects"] = tk.get("subjects")
        out["origins"] = tk.get("origins")
        out["difficulty"] = dl.get("difficultyBenchmarkings")
        return out

    def upload_test_case(self, filename: str, data: bytes, spj: bool = False) -> dict:
        text = self._post_multipart(
            "/api/admin/test_case",
            fields={"spj": "true" if spj else "false"},
            files={"file": (filename, data, "application/zip")}, raw=False)
        return text or {}

    def create_problem(self, payload: dict):
        return self._post("/api/admin/problem", payload)

    def update_problem(self, payload: dict):
        """改 OJ 编程题：载荷须为 create 形状 + id（不能直接发 getProblemOjDto 回显）。"""
        return self._post("/api/admin/problem/update", payload)

    def get_problem_oj_dto(self, problem_id: int) -> dict:
        return self._get("/api/getProblemOjDto", {"problemId": problem_id}) or {}

    def question_tk_page(self, title: str = "", page: int = 1, page_size: int = 20) -> dict:
        return self.question_page(title, page, page_size)

    def question_detail_by_id(self, question_id: int, user_id: int = 0) -> dict:
        """`POST /questionTk/getDetailById` —— 题库详情（data.all 为整篇 markdown 题面）。"""
        return self._post("/questionTk/getDetailById", {
            "questionId": int(question_id), "userId": int(user_id)}) or {}

    # ---------- 题库提交（审计 / 历史代码参考；只读） ----------

    def question_submissions_page(self, tk_id: int, page: int = 1,
                                  page_size: int = 100) -> dict:
        """`GET /studentsSubmitTk/getPageByTkIdT` —— 某题全站提交分页。"""
        return self._get("/studentsSubmitTk/getPageByTkIdT", {
            "page": int(page), "pageSize": int(page_size), "tkId": int(tk_id)}) or {}

    def submission_detail(self, sub_id: int) -> dict:
        """`GET /studentsSubmitTk/getOneBySubId` —— 单条提交详情（含 subCode）。"""
        return self._get("/studentsSubmitTk/getOneBySubId", {"id": int(sub_id)}) or {}

    # ---------- 写接口（前端 2026-12-25 静态逆向，未实测过写） ----------

    def add_test(self, payload: dict):
        """建/改班测基本信息。payload 形状见 references/class-test-work-write-api.md。"""
        return self._post("/teacher/addTest", payload)

    def add_class_test_list(self, items: list[dict]):
        """给班测挂题：items = [{score, theListId, questionId, quesTypeId}]。"""
        return self._post("/teacher/addClassTestList", {"list": items})

    def update_work(self, payload: dict):
        """建/改作业基本信息；返回 data 为新作业 id（编辑时是原 id）。"""
        return self._post("/workTeacher/updateWork", payload)

    def add_work_topics(self, items: list[dict]):
        """给作业挂题：items = [{raceListId, topicListId, score, quesTypeId}]。"""
        return self._post("/workTeacher/addTWorkTopic", {"list": items})


# ---------- 本机浏览器登录页 ----------

_LOGIN_STYLE = """
:root { color-scheme: light; --bg:#f4f0e6; --card:#fffdf7; --ink:#1d2433; --muted:#667085; --line:#d8d1c2; --accent:#b42318; --accent-ink:#fff; --soft:#f7f2e8; --alert-bg:#fef0ed; --alert-line:#f3b7ad; --alert-ink:#8f1d14; }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --bg:#181715; --card:#24221f; --ink:#f4efe4; --muted:#b9b2a5; --line:#4b4439; --accent:#ff8b7c; --accent-ink:#2b0b07; --soft:#2b2823; --alert-bg:#3c1f1a; --alert-line:#7e3a31; --alert-ink:#ffd4ce; } }
* { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 28px 16px; background: radial-gradient(circle at 20% 0%, var(--soft), var(--bg) 58%); color: var(--ink); font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "微软雅黑", sans-serif; }
.card { width: min(100%, 440px); padding: 32px; border: 1px solid var(--line); border-radius: 18px; background: var(--card); box-shadow: 0 18px 60px rgba(61, 48, 30, .13); }
.eyebrow { margin: 0 0 14px; color: var(--accent); font-size: 13px; font-weight: 700; letter-spacing: .08em; }
h1 { margin: 0; font-size: 28px; line-height: 1.2; }
.lead { margin: 12px 0 22px; color: var(--muted); font-size: 14px; line-height: 1.7; }
.alert { margin: 0 0 18px; padding: 11px 13px; border: 1px solid var(--alert-line); border-radius: 10px; background: var(--alert-bg); color: var(--alert-ink); font-size: 14px; line-height: 1.6; }
.alert strong { display: block; margin-bottom: 2px; }
label { display: block; margin: 14px 0 6px; font-size: 14px; font-weight: 600; }
input { width: 100%; padding: 12px 13px; border: 1px solid var(--line); border-radius: 10px; background: var(--card); color: var(--ink); font: inherit; font-size: 16px; outline: none; }
input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(180, 35, 24, .16); }
button { width: 100%; margin-top: 22px; padding: 12px 14px; border: 0; border-radius: 10px; background: var(--accent); color: var(--accent-ink); font: inherit; font-size: 16px; font-weight: 700; cursor: pointer; }
button:hover { filter: brightness(1.08); }
button:focus-visible { outline: 3px solid var(--line); outline-offset: 2px; }
.hint { margin: 14px 0 0; color: var(--muted); font-size: 13px; line-height: 1.6; }
.fine { margin: 18px 0 0; padding-top: 14px; border-top: 1px solid var(--line); color: var(--muted); font-size: 12px; line-height: 1.6; }
code { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; overflow-wrap: anywhere; }
.status { width: 44px; height: 44px; display: grid; place-items: center; border-radius: 50%; background: var(--soft); color: var(--accent); font-size: 26px; font-weight: 700; }
dl { margin: 20px 0 0; display: grid; gap: 10px; }
dl div { display: flex; gap: 16px; justify-content: space-between; border-bottom: 1px solid var(--line); padding-bottom: 10px; }
dt { color: var(--muted); }
dd { margin: 0; font-weight: 600; }
"""


def _login_document(title: str, content: str) -> str:
    return (
        "<!doctype html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        "<meta name=\"color-scheme\" content=\"light dark\">\n"
        f"<title>{html.escape(title)}</title>\n<style>{_LOGIN_STYLE}</style>\n"
        "</head>\n<body>\n<main class=\"card\">\n"
        f"{content}\n</main>\n</body>\n</html>\n"
    )


def _login_form_html(token: str, phone: str = "", error: str = "") -> str:
    alert = ""
    if error:
        alert = (
            '<div class="alert" role="alert"><strong>登录没有成功</strong>'
            f"{html.escape(error)}</div>"
        )
    focus_phone = "" if phone else " autofocus"
    focus_password = " autofocus" if phone else ""
    content = (
        '<p class="eyebrow">爱思创教师助手 · 本机登录页</p>\n'
        '<h1>登录爱思创</h1>\n'
        '<p class="lead">首次使用或登录过期时，在这里输入教师账号。'
        '凭据只保存到这台电脑。</p>\n'
        f"{alert}\n"
        f'<form method="post" action="/{html.escape(token, quote=True)}/">\n'
        '<label for="phone">手机号</label>\n'
        '<input id="phone" name="phone" type="tel" inputmode="numeric" '
        'autocomplete="username" required maxlength="32"'
        f'{focus_phone} value="{html.escape(phone, quote=True)}" '
        'placeholder="请输入手机号">\n'
        '<label for="password">密码</label>\n'
        '<input id="password" name="password" type="password" '
        f'autocomplete="current-password" required{focus_password} '
        'placeholder="请输入密码">\n'
        '<button type="submit">登录并保存凭据</button>\n'
        '</form>\n'
        '<p class="hint">提交后本页会显示结果。看到“登录成功”，就可以关闭本页并回到对话。</p>\n'
        '<p class="fine">此页由本机 Python 临时启动，只监听 127.0.0.1。'
        '密码只用于向爱思创登录接口提交，不写入日志。</p>'
    )
    return _login_document("登录爱思创 · 教师助手", content)


def _login_success_html(result: dict) -> str:
    role = str(result.get("role") or "teacher")
    role_label = {"teacher": "教师", "student": "学生"}.get(role, role)
    content = (
        '<div class="status" aria-hidden="true">✓</div>\n'
        '<p class="eyebrow" style="margin-top:18px">爱思创教师助手 · 本机登录页</p>\n'
        '<h1>登录成功</h1>\n'
        '<p class="lead">凭据已保存到这台电脑。可以关闭本页，回到对话继续。</p>\n'
        '<dl>'
        f"<div><dt>身份</dt><dd>{html.escape(role_label)}</dd></div>"
        f"<div><dt>教师 ID</dt><dd>{html.escape(str(result.get('id') or ''))}</dd></div>"
        '</dl>\n'
        '<p class="fine">凭据文件：'
        f"<code>{html.escape(str(result.get('saved') or ''))}</code></p>"
    )
    return _login_document("登录成功 · 爱思创教师助手", content)


def interactive_login(*, base_url: str | None = None, timeout: float = 300.0,
                      open_browser: bool = True, phone: str = "") -> dict:
    """打开只监听 127.0.0.1 的浏览器登录页，等待用户手动提交账号密码。

    返回 {"ok": True, "role": ..., "id": ..., "saved": ...}，或 {"ok": False, ...}。
    密码只在浏览器 → 本机登录页 → 爱思创接口之间传递，不打印也不写入文件。
    """
    token = secrets.token_urlsafe(24)
    state: dict = {"done": False, "result": None}
    expected_path = f"/{token}/"
    port_holder: dict = {}

    class Handler(BaseHTTPRequestHandler):
        server_version = "AscTeacherLogin/1.0"

        def log_message(self, fmt, *args):
            pass  # 不把带 token 的路径或表单信息写到 stderr

        def _send(self, status: int, text: str):
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; "
                "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()

        def _allowed(self) -> bool:
            expected_host = f"127.0.0.1:{port_holder['port']}"
            if (self.headers.get("Host") or "").lower() != expected_host:
                self._send(400, "Bad Host")
                return False
            if urllib.parse.urlsplit(self.path).path != expected_path:
                self._send(404, "Not Found")
                return False
            return True

        def do_GET(self):
            if self._allowed():
                self._send(200, _login_form_html(token, phone=phone))

        def do_POST(self):
            if not self._allowed():
                return
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                length = -1
            if length < 0 or length > 8192:
                self._send(
                    400, _login_form_html(token, error="提交内容格式不正确。"),
                )
                return
            raw = self.rfile.read(length).decode("utf-8", "replace")
            fields = urllib.parse.parse_qs(raw, keep_blank_values=True)
            entered_phone = (fields.get("phone") or [""])[0].strip()
            password = (fields.get("password") or [""])[0]
            if not entered_phone or not password:
                self._send(
                    400,
                    _login_form_html(token, entered_phone, "请输入手机号和密码。"),
                )
                return
            try:
                client = AscClient(anonymous=True, base_url=base_url)
                info = client.login(entered_phone, password)
            except AscError as exc:
                self._send(
                    401, _login_form_html(token, entered_phone, str(exc)),
                )
                return
            except Exception as exc:  # noqa: BLE001 - 页面应显示错误而不是空响应
                self._send(
                    500,
                    _login_form_html(
                        token, entered_phone, f"登录时出错：{exc}",
                    ),
                )
                return
            result = {
                "ok": True,
                "role": info.get("role") or "teacher",
                "id": info.get("id"),
                "saved": str(DEFAULT_AUTH_PATH),
            }
            state["result"] = result
            state["done"] = True
            self._send(200, _login_success_html(result))

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    port_holder["port"] = httpd.server_address[1]
    url = f"http://127.0.0.1:{port_holder['port']}{expected_path}"
    httpd.timeout = 0.5
    print(f"爱思创登录页：{url}", file=sys.stderr, flush=True)
    if open_browser:
        try:
            opened = bool(webbrowser.open(url))
        except Exception:
            opened = False
        if not opened:
            print(
                "浏览器没有自动打开，请手动访问上面的登录页地址。",
                file=sys.stderr, flush=True,
            )
    deadline = time.monotonic() + max(1.0, float(timeout))
    interrupted = False
    try:
        while not state["done"] and time.monotonic() < deadline:
            httpd.timeout = max(0.05, min(1.0, deadline - time.monotonic()))
            httpd.handle_request()
    except KeyboardInterrupt:
        interrupted = True
    finally:
        httpd.server_close()
    if state["done"]:
        return state["result"]
    if interrupted:
        return {"ok": False, "code": "LOGIN_CANCELLED", "error": "已取消登录。"}
    return {
        "ok": False,
        "code": "LOGIN_TIMEOUT",
        "error": f"等待登录超时（{int(timeout)} 秒），未完成登录。",
    }


# ---------- CLI（登录 / 查看状态） ----------

def _cmd_login(args) -> int:
    cli_phone = (args.phone or "").strip()
    cli_password = args.password
    if getattr(args, "ui", False) or (not cli_phone and not cli_password):
        result = interactive_login(
            timeout=float(getattr(args, "timeout", 300)),
            open_browser=not getattr(args, "no_open", False),
            phone=cli_phone or os.environ.get("ASC_PHONE", "").strip(),
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    phone = cli_phone or os.environ.get("ASC_PHONE", "").strip()
    if not phone:
        print("缺少手机号：--phone 或环境变量 ASC_PHONE", file=sys.stderr)
        return 2
    password = cli_password or os.environ.get("ASC_PASSWORD")
    if not password:
        password = getpass.getpass("爱思创密码（输入不显示）：")
    try:
        client = AscClient(anonymous=True)
        info = client.login(phone, password)
    except AscError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "role": info["role"], "id": info["id"],
                      "saved": str(DEFAULT_AUTH_PATH)}, ensure_ascii=False))
    return 0


def _cmd_whoami(_args) -> int:
    try:
        auth = load_auth()
    except AscError as e:
        print(json.dumps(
            {"ok": False, "code": "AUTH_REQUIRED", "error": str(e)},
            ensure_ascii=False,
        ))
        return 1
    print(json.dumps({
        "ok": True,
        "role": auth.get("role"),
        "id": auth.get("id"),
        "has_satoken": bool(auth.get("satoken")),
        "auth_file": str(DEFAULT_AUTH_PATH),
    }, ensure_ascii=False))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="爱思创接口客户端（登录 / 查看状态）")
    sub = ap.add_subparsers(dest="cmd")
    lg = sub.add_parser(
        "login",
        help="登录：默认打开本机浏览器登录页；给 --phone 时改为终端输入密码",
    )
    lg.add_argument("--phone", default=None, help="手机号（也可用环境变量 ASC_PHONE）")
    lg.add_argument("--password", default=None,
                    help="密码（不推荐写在命令行；默认交互输入或取 ASC_PASSWORD）")
    lg.add_argument("--ui", action="store_true",
                    help="使用本机浏览器登录页（不提供 --phone 时默认启用）")
    lg.add_argument("--no-open", action="store_true",
                    help="只打印登录页地址，不自动打开浏览器")
    lg.add_argument("--timeout", type=int, default=300, metavar="SEC",
                    help="登录页等待秒数（默认 300）")
    sub.add_parser("whoami", help="查看当前凭据是否有 role/id（不显示 token）")
    args = ap.parse_args(argv)
    if args.cmd == "login":
        return _cmd_login(args)
    if args.cmd == "whoami":
        return _cmd_whoami(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
