"""GESP 题目 Markdown → 爱思创站点富文本 HTML。

与 teacherHelper 的 gesp/mdhtml.py 保持同一存库方言（2026-12-29 参考移植）：
- 公式：katex-mathml span（无 .katex-html），浏览器用原生 MathML 渲染；
- 行内代码：<code>；代码块：<pre class="code-block"><code class="hljs language-x">；
  C/C++ 预生成 hljs token span；
- 段落：<p>，软换行 <br>；围栏/行内代码里的 $ 不被当公式。

优先使用 markdown-it-py + latex2mathml（与 teacherHelper 完全一致）；未安装时启用
内置轻量 fallback，保证 ascHelper 在没有额外 Python 依赖时也能正确发布。
"""
from __future__ import annotations

import html as _html
import re

try:  # 可选依赖
    from markdown_it import MarkdownIt
    _MD = MarkdownIt("commonmark", {"html": True, "breaks": True,
                                    "linkify": False}).enable(["table", "strikethrough"])
except Exception:  # noqa: BLE001
    _MD = None

try:
    import latex2mathml.converter as _l2m
except Exception:  # noqa: BLE001
    _l2m = None

from codehl import highlight_cpp

_FENCE_RE = re.compile(r"(```[^\n]*\n.*?```|~~~[^\n]*\n.*?~~~)", re.S)
_INLINE_CODE_RE = re.compile(r"(`[^`\n]+`)")
_DISPLAY_MATH_RE = re.compile(r"\$\$(.+?)\$\$", re.S)
_INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\s)\$(?!\$)")
_MATH_PH = "\ue000{}\ue001"
_CODE_PH = "\ue002{}\ue003"
_CPP_BLOCK_RE = re.compile(
    r'<pre><code class="language-(cpp|c\+\+|cxx|cc|c)">([\s\S]*?)</code></pre>',
    re.IGNORECASE)

_SYMBOLS = {
    "le": "≤", "leq": "≤", "leqslant": "≤", "ge": "≥", "geq": "≥",
    "geqslant": "≥", "ne": "≠", "neq": "≠", "times": "×", "cdot": "·",
    "div": "÷", "pm": "±", "mp": "∓", "to": "→", "rightarrow": "→",
    "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐", "in": "∈",
    "notin": "∉", "subseteq": "⊆", "subset": "⊂", "supseteq": "⊇",
    "infty": "∞", "sum": "∑", "prod": "∏", "int": "∫", "oplus": "⊕",
    "otimes": "⊗", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "dots": "…", "ldots": "…", "cdots": "⋯", "alpha": "α", "beta": "β",
    "gamma": "γ", "delta": "δ", "theta": "θ", "lambda": "λ", "mu": "μ",
    "pi": "π", "sigma": "σ", "omega": "ω", "phi": "φ", "quad": " ",
    "qquad": " ", "mid": "|", "bmod": "mod", "pmod": "mod",
}


def _esc(text: str) -> str:
    return _html.escape(str(text), quote=True)


def _fallback_latex_to_mathml(tex: str) -> str:
    """轻量 LaTeX→MathML fallback（覆盖 GESP 常见公式命令）。"""
    s = str(tex or "")
    i = 0

    def parse_until(stop: str = "") -> str:
        nonlocal i
        parts: list[str] = []
        while i < len(s):
            ch = s[i]
            if stop and ch == stop:
                break
            if ch.isspace():
                parts.append("<mspace width=\"0.2em\"/>")
                i += 1
                continue
            if ch == "\\":
                i += 1
                if i >= len(s):
                    break
                if s[i] in "{}%&|,_;! ":
                    c = s[i]; i += 1
                    if c == "&":
                        parts.append("<mo>&amp;</mo>")
                    elif c == "%":
                        parts.append("<mo>%</mo>")
                    elif c == "{":
                        parts.append("<mo>{</mo>")
                    elif c == "}":
                        parts.append("<mo>}</mo>")
                    elif c == "|":
                        parts.append("<mo>‖</mo>")
                    elif c == ",":
                        parts.append("<mspace width=\"0.15em\"/>")
                    elif c in ";!":
                        parts.append("<mspace width=\"0.25em\"/>")
                    continue
                m = re.match(r"[A-Za-z]+", s[i:])
                if not m:
                    i += 1
                    continue
                name = m.group(0); i += len(name)
                if name in ("left", "right", "big", "Big", "bigl", "bigr"):
                    continue
                if name in ("frac", "dfrac", "tfrac"):
                    a = parse_arg(); b = parse_arg()
                    parts.append(f"<mfrac><mrow>{a}</mrow><mrow>{b}</mrow></mfrac>")
                    continue
                if name in ("binom", "dbinom", "tbinom"):
                    a = parse_arg(); b = parse_arg()
                    parts.append("<mrow><mo>(</mo><mfrac linethickness=\"0\"><mrow>"
                                 + a + "</mrow><mrow>" + b + "</mrow></mfrac><mo>)</mo></mrow>")
                    continue
                if name == "sqrt":
                    a = parse_arg()
                    parts.append(f"<msqrt><mrow>{a}</mrow></msqrt>")
                    continue
                if name in ("text", "mathrm", "operatorname"):
                    m2 = re.match(r"\{([^{}]*)\}", s[i:])
                    if m2:
                        txt = m2.group(1); i += m2.end()
                        parts.append(f"<mtext>{_esc(txt)}</mtext>")
                        continue
                if name in ("begin", "end"):
                    m2 = re.match(r"\{[^{}]*\}", s[i:])
                    if m2:
                        i += m2.end()
                    continue
                if name in ("log", "sin", "cos", "tan", "min", "max", "mod", "gcd"):
                    parts.append(f"<mi>{name}</mi>")
                    continue
                if name in _SYMBOLS:
                    val = _SYMBOLS[name]
                    parts.append(f"<mo>{_esc(val)}</mo>" if len(val) == 1 and not val.isalpha()
                                 else f"<mi>{_esc(val)}</mi>")
                    continue
                parts.append(f"<mi>{_esc(name)}</mi>")
                continue
            if ch in "{}":
                i += 1
                continue
            if ch.isdigit():
                m = re.match(r"\d+(?:\.\d+)?", s[i:])
                tok = m.group(0); i += len(tok)
                parts.append(f"<mn>{tok}</mn>")
                continue
            if ch.isalpha():
                m = re.match(r"[A-Za-z]+", s[i:])
                tok = m.group(0); i += len(tok)
                parts.append(f"<mi>{tok}</mi>")
                continue
            # operators / punctuation
            if ch in "+-=<>≤≥≠×·÷→←":
                parts.append(f"<mo>{_esc(ch)}</mo>")
            elif ch in "()[]|":
                parts.append(f"<mo>{_esc(ch)}</mo>")
            elif ch in ",;:":
                parts.append(f"<mo>{_esc(ch)}</mo>")
            elif ch == "/":
                parts.append("<mo>/</mo>")
            elif ch == "*":
                parts.append("<mo>*</mo>")
            elif ch.isdigit():
                parts.append(f"<mn>{_esc(ch)}</mn>")
            else:
                parts.append(f"<mo>{_esc(ch)}</mo>")
            i += 1
        return "".join(parts)

    def parse_arg() -> str:
        nonlocal i
        while i < len(s) and s[i].isspace():
            i += 1
        if i < len(s) and s[i] == "{":
            i += 1
            inner = parse_until("}")
            if i < len(s) and s[i] == "}":
                i += 1
            return inner
        m = re.match(r"[0-9A-Za-z]", s[i:])
        if m:
            tok = m.group(0); i += 1
            return f"<mn>{tok}</mn>" if tok.isdigit() else f"<mi>{tok}</mi>"
        return ""

    # scanner with subscript/superscript binding
    def parse_seq(stop: str = "") -> str:
        nonlocal i
        out: list[str] = []
        while i < len(s):
            if stop and s[i] == stop:
                break
            base = parse_atom()
            if not base:
                if i < len(s):
                    i += 1
                continue
            # attach _ / ^ following base
            while i < len(s) and s[i] in "_^":
                op = s[i]; i += 1
                sup = parse_arg()
                if op == "_":
                    base = f"<msub>{base}<mrow>{sup}</mrow></msub>"
                else:
                    base = f"<msup>{base}<mrow>{sup}</mrow></msup>"
            out.append(base)
        return "".join(out)

    def parse_atom() -> str:
        nonlocal i
        if i >= len(s):
            return ""
        ch = s[i]
        if ch == "\\":
            save = i
            # parse command as atom
            i += 1
            if i < len(s) and s[i] in "{}%&|,_;! ":
                c = s[i]; i += 1
                if c == "&": return "<mo>&amp;</mo>"
                if c == "%": return "<mo>%</mo>"
                if c == "{": return "<mo>{</mo>"
                if c == "}": return "<mo>}</mo>"
                if c == "|": return "<mo>‖</mo>"
                if c in ",;! ": return "<mspace width=\"0.2em\"/>"
                return ""
            m = re.match(r"[A-Za-z]+", s[i:])
            if not m:
                i += 1; return ""
            name = m.group(0); i += len(name)
            if name in ("frac", "dfrac", "tfrac"):
                a = parse_arg(); b = parse_arg()
                return f"<mfrac><mrow>{a}</mrow><mrow>{b}</mrow></mfrac>"
            if name in ("binom", "dbinom", "tbinom"):
                a = parse_arg(); b = parse_arg()
                return ("<mrow><mo>(</mo><mfrac linethickness=\"0\"><mrow>" + a
                        + "</mrow><mrow>" + b + "</mrow></mfrac><mo>)</mo></mrow>")
            if name == "sqrt":
                a = parse_arg(); return f"<msqrt><mrow>{a}</mrow></msqrt>"
            if name in ("text", "mathrm", "operatorname"):
                m2 = re.match(r"\{([^{}]*)\}", s[i:])
                if m2:
                    txt = m2.group(1); i += m2.end()
                    return f"<mtext>{_esc(txt)}</mtext>"
            if name in ("left", "right", "big", "Big", "bigl", "bigr"):
                return parse_atom()
            if name in ("begin", "end"):
                m2 = re.match(r"\{[^{}]*\}", s[i:])
                if m2: i += m2.end()
                return ""
            if name in ("log", "sin", "cos", "tan", "min", "max", "mod", "gcd"):
                return f"<mi>{name}</mi>"
            if name in _SYMBOLS:
                val = _SYMBOLS[name]
                return (f"<mo>{_esc(val)}</mo>" if val in "≤≥≠×·÷±∓→←⇒⇐∈∉⊆⊂⊇∞∑∏∫⊕⊗⌊⌋⌈⌉…⋯" or val == "|" else
                        (f"<mspace width=\"0.2em\"/>" if val == " " else f"<mi>{_esc(val)}</mi>"))
            return f"<mi>{_esc(name)}</mi>"
        if ch == "{":
            i += 1
            inner = parse_seq("}")
            if i < len(s) and s[i] == "}":
                i += 1
            return f"<mrow>{inner}</mrow>"
        if ch.isspace():
            i += 1
            return "<mspace width=\"0.2em\"/>"
        if ch.isdigit():
            m = re.match(r"\d+(?:\.\d+)?", s[i:])
            tok = m.group(0); i += len(tok)
            return f"<mn>{tok}</mn>"
        if ch.isalpha():
            m = re.match(r"[A-Za-z]+", s[i:])
            tok = m.group(0); i += len(tok)
            return f"<mi>{tok}</mi>"
        i += 1
        return f"<mo>{_esc(ch)}</mo>"

    body = parse_seq()
    if not body:
        body = _esc(s)
    return f"<mrow>{body}</mrow>"


def _math_html(tex: str, display: bool) -> str:
    tex = tex.strip()
    body = ""
    if _l2m is not None:
        try:
            raw = _l2m.convert(tex)
            body = re.sub(r"^<math[^>]*>", "", raw)
            body = re.sub(r"</math>\s*$", "", body)
        except Exception:  # noqa: BLE001
            body = ""
    if not body:
        body = _fallback_latex_to_mathml(tex)
    if not body.strip().startswith("<mrow"):
        body = f"<mrow>{body}</mrow>"
    math = (f"<math><semantics>{body}"
            f'<annotation encoding="application/x-tex">{_esc(tex)}'
            f"</annotation></semantics></math>")
    core = f'<span class="katex"><span class="katex-mathml">{math}</span></span>'
    return f'<span class="katex-display">{core}</span>' if display else core


def _basic_md_render(text: str) -> str:
    """无 markdown-it 时的最小渲染：保留已有 HTML、段落与软换行。"""
    blocks = re.split(r"\n{2,}", text.strip())
    out = []
    for b in blocks:
        if not b.strip():
            continue
        # markdown-it 不会把块级 HTML 包 <p>
        if re.match(r"^\s*<", b):
            out.append(b.strip().replace("\n", "<br>\n") + "\n")
        else:
            out.append("<p>" + b.strip().replace("\n", "<br>\n") + "</p>\n")
    return "".join(out)


def _render_prose(text: str) -> str:
    slots: list[str] = []
    def stash(html: str, ph) -> str:
        slots.append(html)
        return ph.format(len(slots) - 1)
    text = _INLINE_CODE_RE.sub(
        lambda m: stash(f"<code>{_esc(m.group(1)[1:-1])}</code>", _CODE_PH), text)
    text = _DISPLAY_MATH_RE.sub(lambda m: stash(_math_html(m.group(1), True), _MATH_PH), text)
    text = _INLINE_MATH_RE.sub(lambda m: stash(_math_html(m.group(1), False), _MATH_PH), text)
    if _MD is not None:
        out = _MD.render(text)
    else:
        out = _basic_md_render(text)
        out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    def fill(m):
        idx = int(m.group(1))
        return slots[idx] if 0 <= idx < len(slots) else ""
    out = re.sub(_MATH_PH.format(r"(\d+)"), fill, out)
    return re.sub(_CODE_PH.format(r"(\d+)"), fill, out)


def md_to_site_html(md: str) -> str:
    text = md or ""
    if not text.strip():
        return ""
    parts = _FENCE_RE.split(text)
    out = []
    for i, seg in enumerate(parts):
        if not seg:
            continue
        if i % 2 == 1:
            if _MD is not None:
                out.append(_MD.render(seg))
            else:
                m = re.match(r"^(?:```|~~~)([^\n]*)\n([\s\S]*?)(?:```|~~~)\s*$", seg)
                if m:
                    lang = (m.group(1) or "").strip()
                    out.append(f'<pre><code class="language-{_esc(lang)}">'
                               f'{_esc(m.group(2))}</code></pre>\n')
        else:
            out.append(_render_prose(seg))
    html = "".join(out)
    def highlight_block(m):
        code = _html.unescape(m.group(2))
        return (f'<pre class="code-block"><code class="hljs language-{m.group(1)}">'
                + highlight_cpp(code) + "</code></pre>")
    html = _CPP_BLOCK_RE.sub(highlight_block, html)
    html = re.sub(r'<pre><code class="language-([^"]+)">',
                  r'<pre class="code-block"><code class="hljs language-\1">', html)
    html = re.sub(r"<img(?![^>]*\bclass=)",
                  '<img class="editor-image" style="max-width:100%"', html)
    return html
