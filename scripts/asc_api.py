#!/usr/bin/env python3
"""爱思创（https://www.aisichuang.net/tiku）教师端最小 API 客户端。

只依赖 Python 标准库。所有对爱思创的出站请求都应经过这里（默认节流 0.15s，
与 teacherHelper / docs/endpoints.md §7 的约定一致）。

鉴权来源（优先级从高到低）：
  1. 环境变量 ASC_AUTH_JSON —— JSON 字符串，或指向 JSON 文件的路径。支持两种键名：
       四头形态：satoken / X-CSRFToken / csrftoken / sessionid
       短名形态：token / csrf / sid（可另带 role / id）
  2. 默认凭据文件 ~/.config/asc-helper/auth.json（`login` 子命令写入，权限 600）
  3. 都没有 → 提示先运行 `python3 scripts/asc_api.py login --phone <手机号>`

用法：
  python3 scripts/asc_api.py login --phone 13800000000
  python3 scripts/asc_api.py whoami
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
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
            raw = json.loads(text)
        else:
            p = Path(text).expanduser()
            if not p.exists():
                raise AscAuthError(f"ASC_AUTH_JSON 指定的文件不存在：{p}")
            raw = json.loads(p.read_text(encoding="utf-8"))
    elif DEFAULT_AUTH_PATH.exists():
        raw = json.loads(DEFAULT_AUTH_PATH.read_text(encoding="utf-8"))
    if raw is None:
        raise AscAuthError(
            "没有找到爱思创登录凭据。请先运行："
            "python3 scripts/asc_api.py login --phone <手机号>（密码在终端输入，不落盘）"
            "，或设置环境变量 ASC_AUTH_JSON。"
        )
    return normalize_auth(raw)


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


# ---------- CLI（登录 / 查看状态） ----------

def _cmd_login(args) -> int:
    phone = (args.phone or os.environ.get("ASC_PHONE") or "").strip()
    if not phone:
        print("缺少手机号：--phone 或环境变量 ASC_PHONE", file=sys.stderr)
        return 2
    password = args.password or os.environ.get("ASC_PASSWORD")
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
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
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
    lg = sub.add_parser("login", help="手机号+密码登录，保存四个鉴权头到本地凭据文件")
    lg.add_argument("--phone", default=None, help="手机号（也可用环境变量 ASC_PHONE）")
    lg.add_argument("--password", default=None,
                    help="密码（不推荐写在命令行；默认交互输入或取 ASC_PASSWORD）")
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
