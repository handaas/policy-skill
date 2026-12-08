# 国家与地方政策研判与申报匹配（policy-skill）

基于国家及地方公开产业政策、科技立项公示与企业资质专利数据的政策分析工具，输出交互式 HTML 政策看板、多工作表 Excel 申报核验台账、Markdown 摘要速报与结构化 `data.json`。

## 一句话安装

```bash
pip install -r policy-skill/requirements.txt
# （可选）配置远程服务专属环境变量；未配置时自动连接本地 handaas-mcp-server
export POLICY_MCP_URL="https://mcp.handaas.com/policy/policy_bigdata"
export POLICY_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `POLICY_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

`--dry-run` 仅使用内置示例数据验证脚本与输出流程，不调用真实数据接口：

```bash
python3 policy-skill/scripts/validate_config.py --allow-placeholders
python3 policy-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --keyword "智能制造" \
  --dry-run \
  --output-dir policy-skill/output/dry_demo \
  --build
```

### 2. 真实政策与立项核查（含可选 PDF）

```bash
python3 policy-skill/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --keyword "专精特新" \
  --max-pages 1 \
  --output-dir policy-skill/output/case1 \
  --build --pdf

# 基于已有 data.json 重编译与质量复检
python3 policy-skill/scripts/build_deliverables.py \
  --input policy-skill/output/case1/data.json \
  --output-dir policy-skill/output/case1 \
  --pdf

python3 policy-skill/scripts/verify_gate.py --dir policy-skill/output/case1
```

## 交付物清单

| 文件 | 用途 |
| --- | --- |
| `政策补贴筛选与申报看板_<主体>.html` | 离线交互式政策筛选与申报看板（内嵌 SVG 图表，支持 A4 打印） |
| `政策补贴匹配与申报核验台账_<主体>.xlsx` | 4–5 工作表 Excel 台账（立项总览、历年清单、政策项目池、申报口径与企业资质专利门槛核验） |
| `政策研判速报_<主体>.md` | 精简 Markdown 摘要速报 |
| `data.json` | 清洗后的结构化政策数据与 `quality_report` |
| `政策补贴筛选与申报看板_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |
