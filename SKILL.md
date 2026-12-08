---
name: policy-skill
description: >-
  基于国家及地方公开产业政策、科技立项公示与企业资质专利数据的政策研判与申报匹配工具，支持按企业核查历年获批立项及资质专利申报门槛，或按关键词、地区与发文机构检索扶持政策与申报窗口倒计时。
  输出交互式 HTML 政策看板（支持 A4 打印与 PDF 导出）、多工作表 Excel 申报核验台账、Markdown 摘要速报与结构化 data.json。
  触发词：政策查询、政府补贴、科技立项、政策申报、高企补贴、专精特新政策、产业扶持政策、政策匹配。
---

# 国家与地方政策研判与申报匹配（policy-skill）

基于公开产业扶持政策、科技立项公示名录及企业资质/专利数据，提供政策检索、申报窗口期倒计时分级与企业申报门槛对照核验。

## 1. 适用业务场景

- **企业历史获批立项盘点**：查询目标企业历年获批的政府补贴、科技项目与归口层级，辅助评估研发与政策扶持承接能力。
- **产业政策检索与申报排期**：按关键词、地区、政策类型与发文机构检索扶持政策，自动折叠省市区多级转发重复文件，按截止时间标注「开放申报中」「常年受理」「已截止参考」。
- **企业资质与专利门槛对照**：按需核验目标企业现有高新技术企业、专精特新与发明专利存量，对照常见项目申报硬性门槛。

## 2. 支持的查询模式与命令参数示例

```bash
# 1. 按企业核查历年立项、关联政策与资质专利申报门槛
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --keyword "人工智能" \
  --address "广东省,深圳市" \
  --max-pages 1 \
  --output-dir <输出目录> \
  --build

# 2. 按政策主题词、地区与发文机构检索扶持政策并导出 PDF
python3 <SKILL_DIR>/scripts/collect_data.py \
  --keyword "专精特新" \
  --address "江苏省" \
  --max-pages 2 \
  --output-dir <输出目录> \
  --build --pdf

# 可选参数：
#   --pn-type "<政策类型>"   过滤政策文件类型
#   --agency "<发文机构>"    过滤发文部门
#   --policy-id "<ID>"       查询指定政策详情
#   --basic-only             仅采集基础立项与政策检索记录
#   --no-deep-probe          关闭企业资质与专利门槛核验
#   --probe-top N            控制门槛核验上限（默认 10）

# 离线样例验证（不消耗接口额度）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --keyword "智能制造" \
  --dry-run \
  --output-dir <输出目录> \
  --build
```

已有 `data.json` 时可单独编译与复检：

```bash
python3 <SKILL_DIR>/scripts/build_deliverables.py --input <输出目录>/data.json --output-dir <输出目录> [--pdf]
python3 <SKILL_DIR>/scripts/verify_gate.py --dir <输出目录>
```

## 3. 交付物清单及用途

| 文件名 | 用途 |
| --- | --- |
| `政策补贴筛选与申报看板_<主体>.html` | 离线交互式 HTML 看板，展示政府层级与主题分布、申报窗口倒计时队列及企业门槛实证对照，支持 A4 打印 |
| `政策补贴匹配与申报核验台账_<主体>.xlsx` | 4–5 工作表 Excel 台账（含 `政策补贴与立项总览`、`历年获批立项清单`、`政策与科技项目池`（或 `政策检索与窗口期排查池`）、`申报口径与核验清单`、`企业资质专利门槛核验`（启用时）） |
| `政策研判速报_<主体>.md` | 适合团队同步的 Markdown 政策摘要 |
| `data.json` | 清洗后的结构化政策与立项数据及 `quality_report` |
| `政策补贴筛选与申报看板_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |

## 4. 数据口径与边界

- **申报资格核对**：政策发布或申报指南命中不等同于企业符合全部申报条件或已获资助；具体补贴额度、截止时间与附件材料请以最新官方申报通知原件为准。
- **检索上限说明**：当公开检索命中总数显示 `10000` 时可能已触达检索结果上限，按部分结果处理；主题统计仅基于经标题相关性核验且去重后的样本。
- **空值约定**：`-` 表示未披露，`0` 表示确认为零。

## 5. 运行依赖与配置说明

- **运行环境**：Python 3.10+、Node.js（预渲染离线 SVG 图表）；导出 PDF 需 Chromium 或 Playwright。执行 `pip install -r policy-skill/requirements.txt` 安装依赖。
- **服务配置**：远程模式配置专属环境变量 `POLICY_MCP_URL` 与 `POLICY_MCP_TOKEN`；未配置时自动连接本地 `handaas-mcp-server/policy-mcp-server/server/mcp_server.py`。
- **凭证安全**：令牌仅通过受控环境变量或客户端密钥设置注入，切勿提交到 Git 仓库、写入 URL 或打印到日志中。

详见 [交付物规范](references/deliverable-spec.md) 与 [接口参考](references/mcp-tools-reference.md)。
