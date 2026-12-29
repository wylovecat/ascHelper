# 功能 4：GESP 真题解析全流程接口与口径（2026-12-29）

入口：`scripts/gesp.py`。所有站点写操作都经 `scripts/asc_api.py`，遵循 0.15s 节流；
OCR/官方下载不走爱思创站点会话。完整中间产物留在本地任务目录，不把 OCR 密钥或
完整测试数据写入同步盘。

## 1. 官方真题 PDF

- 索引页：`https://gesp.ccf.org.cn/101/1010/index.html`（只允许 `gesp.ccf.org.cn` 域名）。
- 索引页文章链接形如 `/101/1010/<article_id>.html`，标题含「YYYY年M月GESP认证真题」。
- 文章页 PDF 附件形如 `https://gesp.ccf.org.cn/101/attach/*.pdf`，链接文字：
  `CCF GESP YYYY年M月认证 C++ N级试题` / `Python` / `图形化编程`。
- `gesp.py download` 默认只列清单；`--apply --out DIR` 才下载，按级别/年份/月份/语言筛选。
  已存在且大于 1KB 的文件默认复用缓存，`--force` 重下。下载内容校验 `%PDF` 魔数。

## 2. PaddleOCR-VL 配置与契约

- 官方异步 Job API：
  - 提交：`POST https://paddleocr.aistudio-app.com/api/v2/ocr/jobs`
    （multipart：`file=<pdf>` + `model=PaddleOCR-VL-1.8` +
    `optionalPayload` JSON `{useDocOrientationClassify,useDocUnwarping,useChartRecognition}`；
    Header `Authorization: bearer <TOKEN>`）。
  - 轮询：`GET .../api/v2/ocr/jobs/<jobId>`，读 `data.state`
    （pending/running/done/failed）和 `data.extractProgress`；done 后取
    `data.resultUrl.jsonUrl`。
  - 结果：下载 jsonl，每行 `result.layoutParsingResults[]`，写
    `markdown.text` 到 `pages/page-XX.md`，按 `markdown.images` 下载图片到本地
    相对路径，`outputImages` 存到 `output_images/`。
- 凭据查找顺序（绝不打印明文、不写入日志/仓库）：
  1. 环境变量 `GESP_OCR_API_KEY` / `GESP_OCR_BASE_URL` / `GESP_OCR_MODEL`；
  2. `~/.config/asc-helper/gesp.json`（`ocr_key_file` 路径或 `ocr_api_key` /
     `ocr_base_url` / `ocr_model`）；
  3. `--ocr-key-file` 指定文件；
  4. 配置的 `api_key_dir` / `ASC_APIKEY_DIR` / `--api-key-dir`（默认
     `~/.config/asc-helper/keys/`）：官方 Job API 优先 `PP*.txt`（飞桨/星河令牌），
     OpenAI 兼容通道优先 `*siliconflow*.txt`。
- 首次配置使用 `gesp.py setup --ocr-key-file <令牌文件> --dmh <DataMaker路径>`：
  只保存令牌文件路径（不把明文复制进配置），配置写入 `~/.config/asc-helper/gesp.json`
  （chmod 600）；`gesp.py doctor` 只读检查 Python、配置、登录、OCR、typst、g++、
  DataMaker、中文字体并输出 JSON + hint。代码不再包含任何个人机器绝对路径。
- 默认模型 `PaddleOCR-VL-1.8`（官方 Job API 已实测可用，2026-12-29）。
  `optionalPayload` 三个开关默认 False，可用 `--doc-orientation` /
  `--doc-unwarping` / `--chart-recognition` 打开。
- `--ocr-backend auto|paddleocr|openai`：默认 auto 按 base_url 判断，默认走官方
  Job API；旧 OpenAI 兼容通道（如 SiliconFlow）仍保留为备用。旧通道才会请求
  `/models` 探测并回退到可用版本。
- 缓存与续跑：`job.json` 保存 jobId，`--resume-job` 或直接重跑可继续轮询；
  任务完成结果缓存到 `pages/page-XX.md` 与 `raw.md`，不重复消耗额度；`--force`
  才强制重新提交。`--pages N` 只保留前 N 页，`--timeout/--poll-interval` 控制
  轮询。
- 输出清理：`clean_ocr_text` 清理 `<|LOC_*|>` 定位标记、HTML 实体、代码行号与
  页码；保留 `raw.md` 原文，关键数字/公式/答案仍需人工复核。
- 所有 OCR 原文必须保留；后续整理/解析只读不改 raw，关键数字/公式/答案需人工复核。

## 3. GESP 卷面 Markdown 标准（v1.2 摘要）

来源：知识库 `03Resource/template/GESP真题解析markdown格式标准.md`。

固定骨架（无 H1、无 frontmatter、无答案总表）：

```markdown
### 1 单选题（每题 2 分，共 30 分）
**第 1 题** 题干……
A. 选项
B. 选项
C. 选项
D. 选项
> [!answer]- 答案
> B
>
> **解析：** ……
>
> **结论：** 选 **B**。

### 2 判断题（每题 2 分，共 20 分）
**第 1 题** 完整陈述句。
> [!answer]- 答案
> 正确
>
> **解析：** ……
>
> **结论：** 正确。

### 3 编程题（每题 25 分，共 50 分）
#### 3.1 编程题 1
- **爱思创OJ题号**：A9086
- **试题名称**：生成树计数
- **时间限制**：$1.0$ s
- **内存限制**：$512.0$ MB
##### 3.1.1 题目描述
……
##### 3.1.2 输入格式
##### 3.1.3 输出格式
##### 3.1.4 样例
###### 3.1.5 输入样例 1
```text
……
```
###### 3.1.6 输出样例 1
##### 3.1.9 数据范围
##### 3.1.10 题目解析
##### 3.1.11 参考程序
```cpp
……
```
```

硬性规则：
- 单选 15 题、判断 10 题、编程 2 题；单选/判断各自从第 1 题重新编号。
- 单选题干与选项之间空一行；选项 `A. ` 连续四行；单选选项与 callout
  之间不空行；判断题题干与 callout 之间不空行。
- callout 块首 `> [!answer]- 答案`，块内每个非空行带 `> `，块尾后空一行；块内不放代码围栏。
- 单选答案/结论用 `B` / `选 **B**。`；判断用 `正确/错误` / `正确。`；禁止 `✓/✕`、
  `正确答案是`。
- 围栏语言只允许 `cpp` / `text`，开闭围栏前后空行，代码注释中裸 `>` 改 `->`（不改语句）。
- 编程题元数据四项顺序固定（爱思创OJ题号 / 试题名称 / 时间限制 / 内存限制），未知题号
  写「待确认」、无权威值时写「未公布」，不可省略。
- `#####`/`######` 共用连续编号；样例多时编号顺延；真题官方内容/样例/参考程序不能为
  了让门禁通过而擅自改写，发现上游缺陷记录在日志/交付说明里。
- 图片 `images/x.jpg` 必须放在题干与选项之间（判断题题干与 callout/解析中），避免发布
  时丢失；发布链只消费单选/判断题结构。

## 4. 当前会话模型生成解析（analysis-check）

- `normalize` 做确定性版式归一（去 H1/frontmatter/页码、统一三大题节标题、选项和代码围栏），
  `validate --mode draft|submit` 做结构检查。
- OCR 原文往往需要当前会话模型按标准逐题整理：模型读取 `raw.md` 与标准，写 `paper.md`
  的题干/选项/答案，并把每题解析写入 callout、编程题解析/参考程序写入对应小节。
- `analysis-check --paper paper.md [--compile] [--out report.json]`：
  - submit 档校验题量 15/10/2、答案体例、解析非空、禁词、围栏语言；
  - `--compile` 额外用 `g++ -std=c++17 -O2` 编译两道编程题参考程序并跑全部样例，
    比对输出（样例之前用空行/`to` 等注意转义），报告落 `analysis_check.json`。
- 解析质量要求：结论能由正文推出；计数/复杂度/组合给出可复算过程；变量名与参考程序一致；
  真题官方矛盾或 OCR 不确定项写进清单，不编造。

## 5. 编程题测试数据（DataMaker）与上传 zip

- `data-prepare --paper paper.md --problem 1|2 --code A9086 --out out/T1 [--special-judge]`
  - 从卷面编程题提取 `statement.md`（去掉解析/参考程序，保留题面、输入输出、样例、数据范围）；
  - 提取成对样例写 `samples/N.in|N.out`；
  - 调 `gen_data.prepare_agent` 建 DataMaker 工作区并写 `agent_task.json`，提示当前会话
    模型在 `agent/` 写 `std.cpp / plan.json / gen.cpp / validator.cpp`（SPJ 加 `checker.cpp`，
    建议写 `brute.cpp`）。
- `data-check --code A9086 --out out/T1 [--package]` 调 `gen_data.check_agent` 跑 DataMaker
  主流程/编译/对拍/杀伤率/质量门禁；通过后只保留 `generator/` 源码，完整 `.in/.ans` 留在
  本地 DataMaker 工作区；`--package` 顺便产出 `<out>/A9086_data.zip`。
- `data-package --src <DataMaker工作区/目录/zip> --out <dir>/A9086_data.zip [--statement ...]`
  - 找 `tests/*.in|*.out|*.ans`；`tests/` 为空时自动读 `tests-archive/*.in.gz|*.ans.gz`
    并解压进上传 zip；没有 tests 则找任意目录下成对文件，**忽略 samples/**；
  - 重建为站点要求的根级扁平 `N.in/N.out`，DEFLATE 压缩，点数 ≤200、包 ≤50MB；
  - 同目录写 `statement.md`、`meta.json`（qid/title/时限/内存/点数）。
- GESP/蓝桥杯/海淀区等来源按自制题口径：样例化保存，重新生成强数据；不得伪装官方完整数据。

## 6. Typst 解析文档

- 参考模板：`0x0E00_GESP考级/0x0E18_GESP八级/26.12/analysis.typ`。
- `typst --paper paper.md --out analysis.typ --pdf analysis.pdf [--title ... --date ...]`
  - 从卷面提取答案速查表、单选/判断题解析、编程题题意思路与参考程序；
  - 转换 Markdown/行内/显示 LaTeX 到 Typst 数学（`\le→lt.eq`、`\times→times`、
    `\sum→sum`、`\frac→a/b`、`\sqrt→sqrt()`、`\bmod→mod` 等），代码写
    `.gesp_typst_assets/T*.cpp` 并用 `#raw(read(...), block:true, lang:"cpp")` 渲染；
  - 沿用参考模板 A4、2cm 页边距、行号代码块、红色答案标记、`#sep` 分隔、标题编号；
  - 调 `typst compile` 导出 PDF，失败回传 stderr；字体按
    `fira code / LXGW WenKai / Noto Serif CJK SC / SimSun` 回退。
  - 本机验证（2026-12-29）：用知识库 `GESP8级26.09真题解析.md` 生成并编译成功，
    输出约 500KB PDF。

## 7. 爱思创站点接口（GESP 题库 / 组卷 / 编程题）

`asc_api.py` 新增封装均为 teacherHelper 已实测接口（详见 `references/endpoints.md`）：

| 方法 | 端点 | 说明 |
|---|---|---|
| GET | `/gesp/student/getListLabelCode` | 取 `gesp_level/past_year/model_year` 标签表，**不硬编码 id** |
| POST | `/gesp/teacher/examAdd` | 建考试；返回含 `id` |
| POST | `/gesp/teacher/addExamQues` | 整体替换单选/判断 `{id, questionList}`（字段存站点富文本 HTML，见 §7.1） |
| POST | `/gesp/teacher/addExamProgramItem` | 整体替换编程题挂载 `{id, questionTypeList}` |
| GET | `/gesp/teacher/examInfo` | 考试详情：`questionList`、`totalScore` |
| GET | `/gesp/teacher/listExamProgramItem` | 编程题唯一读回口（`displayId` 只在这里） |
| POST | `/gesp/teacher/examList` | 考试列表（查同名） |
| POST | `/questionTk/getPage` | 按题号/题名查题库 |
| GET | `/lable/TkChooseQuestion` + `/difficulty/getDifficultyList` | 建题标签（知识点/课程/来源/难度） |
| POST | `/api/admin/test_case` | multipart 上传根级扁平 zip，返回 `{id, info}` |
| POST | `/api/admin/problem` | 建编程题，返回 `id` |
| GET | `/api/getProblemOjDto` | 按内部 id 回读题目 |
| POST | `/api/admin/problem/update` | 改已发布编程题：create 形状 + `id`，保留 `test_case_id/test_case_score` |

### 7.1 站点题目富文本 HTML 方言（参考 teacherHelper mdhtml.py）

- 站点 GESP 单选/判断题的 `questionName`、`optionValue`、`questionAnswer` 存的是 **HTML**，
  不能发裸 Markdown：公式会显示成 `$6\ 3$`，代码块会变普通文本。
- 本 skill 已内置 `scripts/site_html.py` + `scripts/codehl.py`（移植 teacherHelper 口径）：
  - 数学：`<span class="katex"><span class="katex-mathml"><math><semantics><mrow>…</mrow>
    <annotation encoding="application/x-tex">TEX</annotation></semantics></math></span></span>`；
  - 行内代码 `<code>`；代码块 `<pre class="code-block"><code class="hljs language-cpp">`
    并预生成 `hljs-keyword/hljs-type/hljs-string/...` token span；
  - 段落 `<p>`，软换行 `<br>`；围栏/行内代码中的 `$` 不被当公式。
- 有 `markdown-it-py` + `latex2mathml` 时与 teacherHelper 完全一致；未安装时使用内置
  fallback（Markdown 段落 + 轻量 LaTeX→MathML），仍能正常显示公式与代码。
- 修复已有考试时直接取新 payload 调 `exam_ques_add(exam_id, qlist)` 整体替换并回读检查。

口径与坑：
- 站内题号是 `displayId`（如 `A9086`），建题 `questionId`/`questionTitle` 用
  `G{级}{年4}{月2}{序2}`，**真题加 Z 前缀**；题号按卷面顺序连续两位。
- 考试名统一 `GESP_{年}_{月}_{级}_{类型}`，如 `GESP_2026_12_8_真题`；
  考级/年份标签按 `labelName` 从实时标签表查（如 `GESP八级`、`2026真题`），缺失只提示不硬填。
- 建题 payload 字段对齐站点：`description / input_description / output_description /
  titlePrompt / hint / samples / time_limit / memory_limit / test_case_id /
  test_case_score / knowledge / subject / origin / difficulty / ...`；样例抽不出时
  在动站点前拦下，不造假样例；默认 `isShowQuestion=隐藏`。
- **题面五块口径（对齐 teacherHelper code_problem）**：
  - `description` 去掉 `# 题名` 与 `## 题目描述` 标题，`input_description`/`output_description`
    按 `## 输入格式/输出格式` 切分；
  - `titlePrompt` 必须抽取「提示/说明/数据范围」段（数据范围不能丢），`hint` 只放题目背景；
  - 提交题面里的行内公式规范为 `\leq / \geq / \ldots` 等站点稳定写法，避免 `\le` 等差异；
  - 修改已发布编程题用 `gesp.py update-problem --qid A3061 --statement fixed.md [--apply]`
  （默认只读 plan），底层调 `POST /api/admin/problem/update`，载荷是 **create 形状 + `id`**，
  并原样带回 `test_case_id/test_case_score/知识点/课程/来源/难度/状态` 后回读核对。
  `upload-problem` / `update-problem` 都会先跑题面自检（重复标题、数据范围缺失、公式 \le/\ge/\dots 等）。
- 编程题引用先干跑查齐（`_find_tiku` 按 displayId 精确），查不到不建考试（零残留）；
  上传失败保留 receipt 中已完成的 `test_case_id/exam_id` 供续跑，**不自动删除考试**。
- `upload-problem` / `upload-paper` 默认只读 `plan`；只有用户明确确认才加 `--apply`；
  同名/同题号重复预检在写之前拦截，`upload-paper --allow-duplicate` 才允许同名新建。
- 写后读回：考试用 `examInfo.questionList` 数量 + `listExamProgramItem` 的 displayId +
  `totalScore` 交叉核对；编程题用 `getProblemOjDto` 标题核对。

## 8. 实测踩坑记录（2026-12-29，2026.6 C++ 八级）

- 官方 Job API 一次提交整个 PDF，返回 jsonl 的 result 中 `layoutParsingResults[]` 每项一页；
  官方通道输出质量明显优于旧 OpenAI 兼容通道（包含单选/判断答案表、公式、代码、编程题元数据）。
- 官方 OCR 输出常带：
  - `□ A. ...` 选项复选框 → normalize 转 `A. ...`；
  - 判断题答案表可能是 HTML `<table>`（合并单元格）→ normalize 转 Markdown 表格并把 ✓/✗ 转正确/错误；
  - 行内公式带空格 `$ O(n) $` → normalize 去首尾空白；代码区可能仍带行号，整理时由当前会话模型清理/加围栏。
- 题库题名可能使用部首兼容字符（如 `[GESP-8.2606.T1]线⽹建设`），精确 UTF-8 搜索会漏：
  `site-check` 用 `--level/--year/--month` 拼 ASCII 前缀 `[GESP-8.2606.T1]` 查询，
  并按 NFKC 归一化题名比对。
- `typst` 子命令必须传绝对路径给 `typst compile`（相对 `--out` 已在实现中 resolve）。
- `data-package` 在 DataMaker `tests/` 为空时不能回退到 `samples/`（样例不是测试点），
  已改为读取 `tests-archive/*.gz`，没有成对测试点直接报错。
- 卷面校验禁词 `✓/✕` 是全文检查：已有解析稿里若用 ✓ 表示“验算一致”也会被拦，
  解析正文应改用中文“一致/已核对”；`normalize` 只在 OCR 答案表里做汉字替换。

## 9. 安全与边界

- 凭据：`ASC_AUTH_JSON` / `~/.config/asc-helper/auth.json`；OCR key 只从文件/环境读，
  不回显；登录失效走 `asc_api.py login`，不在对话索要密码。
- 官方 PDF 仅从 `gesp.ccf.org.cn` 下载；OCR 将 PDF 上传到配置的 PaddleOCR 服务（默认官方 Job API），执行前确认
  教师知悉；摘要/元数据不包含密钥。
- 写操作不可逆（站点删考试/删题不是本 skill 默认能力）；必须 plan → 用户确认 → apply。
- 完整测试数据只保留本地 DataMaker 工作区；交付目录只放生成器源码、上传 zip、回执。
