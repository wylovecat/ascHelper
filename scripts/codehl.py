"""GESP 题面代码块 → 站点 hljs 着色 span(2026-10-21,第一百四十一批)。

**为什么要在服务端着色**:站点出题页存的是**已着色 HTML** —— 官方题(G520260925、
近几场真题)的 `<code class="hljs language-cpp">` 里带着
`<span class="hljs-keyword">`/`hljs-type`/… 这些 token span,显示页只吃存库的 HTML
与站点自带的 highlight.js 主题 CSS,不会对空壳 `<code class="hljs">` 再跑一遍着色。
我们此前只发结构与 class(mdhtml 的旧注释写着"着色是后续增强"),于是题面代码块
在站点上是黑白文字。

**口径**:
- 零依赖、只做 C++(与前端 `src/codehl.js` 同一套词法思路;GESP 选择题围栏在
  导入归一化时已统一为 ```cpp);
- 输出**标准 hljs 类名**(站点 CSS 是 atom-one-light/dark 两套主题,见
  `chunk-19551570` 的 `.hljs-keyword` 等规则),颜色由站点主题决定,不写死内联色;
- 只做词法级着色,不解析语义(函数名靠"后面紧跟 `(`"猜);不追求与 highlight.js
  逐 token 一致 —— 覆盖关键字/类型/内置名/字面量/数字/字符串/注释/预处理;
- 输入的源码会先转义 `& < >` 再落 span;剥掉标签、反转义后必须逐字等于原文
  (`regression_kp_submit.py` 钉住)。
"""
from __future__ import annotations

import re

# 与前端 codehl.js 同步的 C++ 词表;另补 hljs 主题里单独配色的内置名/字面量。
KEYWORDS = frozenset({
    "alignas", "alignof", "asm", "auto", "break", "case", "catch", "class",
    "const", "constexpr", "continue", "decltype", "default", "delete", "do",
    "dynamic_cast", "else", "enum", "explicit", "export", "extern", "for",
    "friend", "goto", "if", "inline", "mutable", "namespace", "new",
    "noexcept", "operator", "private", "protected", "public", "register",
    "reinterpret_cast", "return", "sizeof", "static", "static_assert",
    "static_cast", "struct", "switch", "template", "this", "throw", "try",
    "typedef", "typeid", "typename", "union", "using", "virtual", "volatile",
    "while",
})

TYPES = frozenset({
    "char", "char16_t", "char32_t", "double", "float", "int", "long", "short",
    "signed", "unsigned", "void", "wchar_t", "size_t", "ssize_t", "int64_t",
    "uint64_t", "int32_t", "uint32_t", "int16_t", "uint16_t", "string",
    "wstring", "vector", "map", "set", "multiset", "multimap", "pair", "tuple",
    "queue", "stack", "deque", "list", "array", "bitset", "complex",
    "priority_queue", "unordered_map", "unordered_set", "istream", "ostream",
    "ifstream", "ofstream", "stringstream", "string_view",
})

# highlight.js 的 C++ 词法把 bool/true/iostream 常用名归在 built_in/ literal,
# 主题里颜色与 type 不同 —— 对齐官方存量题的样子。
BUILTINS = frozenset({
    "bool", "cin", "cout", "cerr", "clog", "endl", "flush", "not", "and", "or",
    "xor", "bitand", "bitor", "compl", "not_eq", "and_eq", "or_eq", "xor_eq",
    "uint8_t", "int8_t", "uintptr_t", "intptr_t", "max", "min", "abs", "swap",
    "sort", "reverse", "push_back", "pop_back", "begin", "end", "size",
    "empty", "clear", "sqrt", "pow", "memset", "printf", "scanf", "strlen",
})

LITERALS = frozenset({"true", "false", "nullptr", "NULL"})

# 顺序即优先级:注释/字符串先吃掉(里面的 //、#、关键字不再单独上色),
# 预处理指令整行单独处理,最后才是数字与标识符。
_TOKEN_RE = re.compile(
    r"//[^\n]*"
    r"|/\*[\s\S]*?\*/"
    r'|"(?:\\.|[^"\\\n])*"?'
    r"|'(?:\\.|[^'\\\n])*'?"
    r"|^[ \t]*#[^\n]*"
    r"|\b(?:0[xX][0-9a-fA-F]+|0[bB][01]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)[uUlLfF]*"
    r"|\b[A-Za-z_]\w*\b",
    re.M,
)

_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;"}


def escape_html(text: str) -> str:
    """只转义会破坏 HTML 结构的三个字符(与前端 escapeHtml 同口径)。"""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _span(cls: str, body: str) -> str:
    return f'<span class="{cls}">{escape_html(body)}</span>'


def _token_class(tok: str, nxt: str) -> str:
    head = tok[0]
    if head == "/":
        return "hljs-comment"
    if head in "\"'":
        return "hljs-string"
    if head.isdigit():
        return "hljs-number"
    if tok in LITERALS:
        return "hljs-literal"
    if tok in KEYWORDS:
        return "hljs-keyword"
    if tok in TYPES:
        return "hljs-type"
    if tok in BUILTINS:
        return "hljs-built_in"
    if nxt == "(":
        return "hljs-title"          # 函数名:紧跟 ( —— 词法猜测,不求准
    return ""


def _directive(tok: str) -> str:
    """预处理指令 → `<span class="hljs-meta">#<span class="hljs-keyword">…`。

    不把整行都塞进 meta:include 的头文件/字符串按 hljs-string(绿)、define 的宏名
    按 hljs-title(蓝),与官方存量题的嵌套形态一致;其余尾部照常词法着色。
    """
    lead = tok[: len(tok) - len(tok.lstrip(" \t"))]
    body = tok[len(lead):]
    # `#` 与指令名之间的空白原样保留(`#  include` 是合法写法;吞掉就不满足
    # "剥标签反转义后逐字等于原文")。
    m = re.match(r"#([ \t]*)([A-Za-z_]\w*)(.*)$", body, re.S)
    if not m:
        return lead + _span("hljs-meta", body)
    gap, name, tail = m.group(1), m.group(2), m.group(3)
    head = (lead + '<span class="hljs-meta">#' + escape_html(gap)
            + '<span class="hljs-keyword">' + escape_html(name)
            + "</span></span>")
    if name == "include":
        m2 = re.match(r"([ \t]*)(<[^>\n]*>|\"[^\"\n]*\")(.*)$", tail, re.S)
        if m2:
            return (head + escape_html(m2.group(1))
                    + _span("hljs-string", m2.group(2))
                    + highlight_cpp(m2.group(3)))
    elif name in ("define", "undef"):
        m2 = re.match(r"([ \t]+)([A-Za-z_]\w*)(.*)$", tail, re.S)
        if m2:
            return (head + escape_html(m2.group(1))
                    + _span("hljs-title", m2.group(2))
                    + highlight_cpp(m2.group(3)))
    return head + highlight_cpp(tail)


def highlight_cpp(src: str) -> str:
    """C++ 源码 → 已转义的 hljs 着色 HTML(嵌进站点 `<code class="hljs">`)。"""
    text = str(src or "")
    if not text:
        return ""
    out: list[str] = []
    last = 0
    for m in _TOKEN_RE.finditer(text):
        tok = m.group(0)
        if not tok:                  # 防零宽匹配死循环
            continue
        if m.start() > last:
            out.append(escape_html(text[last:m.start()]))
        if tok.lstrip(" \t").startswith("#"):
            out.append(_directive(tok))
        else:
            cls = _token_class(tok, text[m.start() + len(tok):m.start() + len(tok) + 1])
            out.append(_span(cls, tok) if cls else escape_html(tok))
        last = m.end()
    if last < len(text):
        out.append(escape_html(text[last:]))
    return "".join(out)
