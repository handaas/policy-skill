# 国家与地方政策研判与申报匹配（policy-skill）

基于国家及地方公开产业政策、实时在报科技项目库、历年立项公示名录及企业高企/荣誉资质与专利数据的政策研判工具，支持**企业政策综合核查**、**可申报资金项目精准匹配（`grant_match`）**、**区域产业政策全景追踪（`region_policy`）**及**多企业立项与资质对标（`compare`）**四大业务场景，全场景统一交付**可编辑 Word 专报（`.docx`，含独立 A4 报告封面、中文字体使用微软雅黑，语言设为 `zh-CN`、顶部「数据洞察」、高清 2x Retina 嵌入式图表、结构化清单与行动路线图及文末两个附录）+ 结构化数据包（`data.json`）**。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 policy-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/policy-skill
   国内环境：https://gitee.com/handaas/policy-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：配置 POLICY_MCP_URL（默认地址 https://mcp.handaas.com/policy/policy_bigdata，平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 POLICY_MCP_TOKEN 仅作为本 Skill 专属环境变量 POLICY_MCP_TOKEN 注入运行 Python 的进程，不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 Word 专报（.docx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

POLICY_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 policy-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r policy-skill/requirements.txt
python3 policy-skill/scripts/install_charts.py

# （可选）配置远程在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export POLICY_MCP_URL="https://mcp.handaas.com/policy/policy_bigdata"
export POLICY_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `policy-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `POLICY_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **远程在线接入（推荐）**：在运行 Python 的进程中注入 `POLICY_MCP_URL` 与 `POLICY_MCP_TOKEN`；客户端直接读取进程环境变量，不从 Skill 目录配置文件读取密钥。接入后可运行 `python3 scripts/validate_config.py --allow-placeholders` 与 `python3 scripts/mcp_client.py ping` 核验连通与工具元数据。
- **本地 STDIO 联调（可选）**：未配置远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起相邻仓库 `handaas-mcp-server` 下的专属服务；网关凭据保留在服务端 `.env` 中（可用 `HANDAAS_MCP_SERVER_ROOT` 与 `HANDAAS_UNIFIED_ENV` 指定路径），本 Skill 不读取、不复制、不打印密钥。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

`--dry-run` 仅使用内置样例数据验证脚本、离线图表渲染与交付物检查，不调用真实数据接口：

```bash
python3 policy-skill/scripts/validate_config.py --allow-placeholders
python3 policy-skill/scripts/collect_data.py \
  --mode grant_match \
  --enterprise "示例科技有限公司" \
  --keyword "人工智能" \
  --dry-run \
  --output-dir policy-skill/output/dry_demo \
  --build
```

### 2. 四大实战场景

```bash
# 场景 A：企业历年全量立项 + 关联政策 + 资质专利门槛综合核查（默认模式）
python3 policy-skill/scripts/collect_data.py \
  --enterprise "科大讯飞股份有限公司" \
  --keyword "人工智能" \
  --output-dir policy-skill/output/policy_ai_iflytek \
  --build

# 场景 B：可申报资金项目精准匹配与倒计时排期（grant_match）
python3 policy-skill/scripts/collect_data.py \
  --mode grant_match \
  --enterprise "科大讯飞股份有限公司" \
  --keyword "人工智能" \
  --min-grant "50" \
  --output-dir policy-skill/output/policy_grant_match_iflytek \
  --build

# 场景 C：区域产业政策全景追踪与重点政策全文精读（region_policy，无需单企业）
python3 policy-skill/scripts/collect_data.py \
  --mode region_policy \
  --keyword "低空经济" \
  --address "广东省" \
  --pub-start "2025-01-01" \
  --output-dir policy-skill/output/policy_region_gd_lowalt \
  --build

# 场景 D：多企业政策立项、荣誉资质与专利实力横向对标（compare）
python3 policy-skill/scripts/collect_data.py \
  --compare "科大讯飞股份有限公司,中科寒武纪科技股份有限公司,杭州海康威视数字技术股份有限公司" \
  --output-dir policy-skill/output/policy_compare_ai \
  --build
```

关键词政策与科技项目、申报匹配、区域政策明细按各自常规页数采集。总量稳定且少量补页可取全时，默认每个范围最多追加 2 页。填写 `--max-pages` 可限定明细页数并关闭补页。可通过环境变量 `HANDAAS_TAIL_PAGES` 将补页上限设为 0 至 10 页。

关键词检索显示 10,000 条时，采集过程提示可能已达总量显示上限。实测人工智能政策与申报指南在每页 50 条时，第 201 页仍各有 50 条不同于第 200 页的记录。整体总量待核实，报告展示已核查样本和代表记录。默认场景和 `grant_match` 可添加 `--policy-date-strata "2023-01-01:2023-12-31,2024-01-01:2024-12-31,2025-01-01:2025-12-31" --max-pages 12 --page-size 50`，按互不重叠的发布时间范围取样。各时间段共用 12 页预算，每段至少 1 页。某段提前采完时，剩余页数分给后续时间段。报告逐段披露核查条数，触及上限的时间段单列说明。

### 3. 基于已有 `data.json` 重编译与复核交付质量

```bash
python3 policy-skill/scripts/build_deliverables.py \
  --input policy-skill/output/policy_ai_iflytek/data.json \
  --output-dir policy-skill/output/policy_ai_iflytek

python3 policy-skill/scripts/verify_gate.py policy-skill/output/policy_ai_iflytek
```

## 交付物清单

全场景严格交付以下 2 项文件（零 `.html` / `.xlsx` / `.md` / `.pdf` 冗余文件），并通过 `verify_gate.py` 内置交付质量校验：

| 交付物类型 | 适用场景 | 用途说明 |
| --- | --- | --- |
| 可编辑 Word 专报（`*.docx`） | 全场景（企业综合 / 资金匹配 / 区域政策 / 多企对标） | 独立 A4 报告封面（首页隐藏页眉页脚，采用场景插图）、中文字体使用微软雅黑，语言设为 `zh-CN`、核心 KPI、顶部「数据洞察」、4–5 张高清 2x Retina 嵌入式 ECharts 图表、申报清单/资质核验/行动路线图，以及文末两个附录（`附录一：口径与边界` + `附录二：指标口径与专业术语注释`） |
| 结构化数据包（`data.json`） | 全场景 | 清洗建模后的结构化数据、`data_insights`、`pagination` 与 `quality_report` |

### 快速查看示例交付物

全部业务场景示例成品已整理在 [examples/README.md](examples/README.md)，点击下方链接可直接快速查看：

| 示例场景 | 模式 | 快速查看 |
| --- | --- | --- |
| “人工智能” 政策大数据报告 | `enterprise` | [Word](examples/policy_ai_iflytek/政策研判与申报核验专报_科大讯飞股份有限公司.docx) · [JSON](examples/policy_ai_iflytek/data.json) · [说明](examples/policy_ai_iflytek/README.md) |
| 科大讯飞 vs 中科寒武纪 vs 海康威视 · 政策立项与科创资质横向对标报告 | `compare` | [Word](examples/policy_compare_ai/多企业政策立项与资质对标专报_科大讯飞_vs_中科寒武纪_vs_海康威视.docx) · [JSON](examples/policy_compare_ai/data.json) · [说明](examples/policy_compare_ai/README.md) |
| 科大讯飞股份有限公司 · 人工智能 可申报资金项目精准匹配报告 | `grant_match` | [Word](examples/policy_grant_match_iflytek/可申报资金项目匹配专报_科大讯飞股份有限公司_·_人工智能.docx) · [JSON](examples/policy_grant_match_iflytek/data.json) · [说明](examples/policy_grant_match_iflytek/README.md) |
| 广东省「低空经济」产业政策全景追踪报告 | `region_policy` | [Word](examples/policy_region_gd_lowalt/区域产业政策全景追踪专报_广东省_·_低空经济.docx) · [JSON](examples/policy_region_gd_lowalt/data.json) · [说明](examples/policy_region_gd_lowalt/README.md) |

## 目录结构与延伸阅读

```text
policy-skill/
├── README.md                      # 安装、配置与使用指南
├── PRODUCT_README.md              # 面向业务用户的产品介绍与场景说明
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── examples/                      # 业务场景示例交付物与说明（见 examples/README.md）
├── references/
│   ├── deliverable-spec.md        # 交付物规范与数据口径
│   └── mcp-tools-reference.md     # MCP 工具参考 — policy-mcp-server
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按场景清单离线编译交付物
    ├── verify_gate.py             # 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 校验与安装
    ├── mcp_client.py              # 专属单域 MCP 客户端
    ├── validate_config.py         # 环境与配置自检
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [产品介绍与业务场景说明（PRODUCT_README.md）](PRODUCT_README.md)
- [业务场景示例交付物总览（examples/README.md）](examples/README.md)
- [`policy-skill` 交付物规范与数据口径](references/deliverable-spec.md)
- [MCP 工具参考 — policy-mcp-server](references/mcp-tools-reference.md)
