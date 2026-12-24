# PowerProof

面向嘉立创 EDA 的**数据手册驱动 + 国标安规感知**电源设计 Agent 内核。

当前版本先解决两个最关键的问题：

1. Agent 自己下载电源芯片数据手册，建立带页码引用的本地知识库；
2. 在设计阶段把 GB/T 16935.1 / GB 4943.1 的爬电距离和电气间隙变成可执行的布局约束，并检查 PCB 快照。

> 不使用本地 Ollama `qwen2.5-coder:7b` 作为默认后端。默认由 Codex/任意 Agent 通过 CLI 驱动；模型层保持可插拔，不把任何本地模型写死。

## 已实现能力

- 数据手册下载：官方 URL、产品页解析、DuckDuckGo 兜底、PDF 校验、SHA256 和来源记录。
- PDF 知识库：按页提取、分块、SQLite FTS5 检索、页码/URL 引用。
- 器件画像：正则抽取 + 可审阅的 `curated_facts.yaml`，保留 page/section/quote，明确标记 `machine_draft`。
- 国标表包：`GB/T 16935.1-2023` 和 `GB 4943.1-2022` 两个可替换 JSON 数据包，支持 `--pack` 导入外部复核表包。
- 安规计算：工作电压、峰值、污染等级、材料组、CTI、海拔、绝缘类型、过压类别。
- PCB 快照检查：Shapely 2D 铜皮距离、对象级违规、HTML/Markdown 报告、退出码。
- 设计规划：Buck/Boost 初版方程、器件选择、反馈分压、热估算、安规约束写入 `DesignPlan`。
- Codex Skill：`.agents/skills/powerproof/SKILL.md`，指导 Agent 先查数据手册、再算安规、再出设计。

## 快速开始

```powershell
cd work/powerproof
python -m pip install -e ".[dev]"
python -m pytest -q

powerproof doctor
powerproof kb fetch TPS54331
powerproof kb search "reference voltage" --part TPS54331
powerproof kb profile TPS54331
```

### 安规计算

```powershell
# 250 V RMS，基本绝缘，PD2，IIIa 材料组，海拔 2000 m
powerproof safety calc `
  --voltage 250 --peak 353 `
  --insulation basic --pollution 2 --material IIIa `
  --ovc II --altitude 2000

# 400 V DC，加强绝缘的 PCB 快照检查
powerproof safety check examples/hv_400v_fail_snapshot.json `
  --insulation reinforced --json
```

### 设计规划

```powershell
powerproof design plan examples/buck_5v2a.yaml --out runs/buck_5v2a
powerproof design plan examples/boost_12v1p5a.yaml --out runs/boost_12v1p5a
powerproof design simulate examples/buck_5v2a.yaml --out runs/buck_5v2a
```

输出目录包含 `spec.yaml`、`plan.json`、`plan.md` 和 `average_simulation.json`。`plan.md` 会把 required clearance/creepage 和布局约束直接列出来，供后续 EDA 后端或人工复核使用。平均模型只是早期筛查，不等于开关级 SPICE。

## 数据手册知识库

下载的数据手册保存在 `data/datasheets/<part>/`，PDF 默认被 `.gitignore` 忽略；元数据和哈希保存在 `provenance.json`。知识库数据库在 `data/kb/powerproof.sqlite3`。

```text
kb fetch PART     下载 + 解析 + 建索引 + 生成 profile
kb reindex PART   复用已有 PDF，重新抽取和建索引
kb search QUERY   返回页码、章节、原文片段和来源 URL
kb profile PART   查看器件画像和证据
kb list           查看已索引版本
kb prompt PART    生成用于模型抽取的带证据提示词
```

数据手册抽取不会凭空补值。没有证据的字段会缺失并保留 `machine_draft`，设计器会显示 warning；有 `curated_facts.yaml` 时只覆盖匹配键，并保留页码引用。

## 国标安规

默认表包：

- `data/standards/gb16935_2023.json`
- `data/standards/gb4943_2022.json`

**重要边界**：默认表包标记为 `design_aid_unverified`，是设计早期筛查用的公开数据快照，不是标准正文的替代品，也不是认证结论。正式项目应导入由有资质人员复核的表包：

```powershell
powerproof safety calc --pack path/to/reviewed_gb_pack.json ...
powerproof safety check board.json --pack path/to/reviewed_gb_pack.json
```

当前几何检查是 2D 铜到铜保守距离，不做 3D 表面路径、开槽绕行、涂层减距或产品标准优先级判断；这些都在报告中列为限制。

## 目录

```text
src/powerproof/
  kb/        数据手册下载、PDF 抽取、SQLite FTS5、检索
  safety/    国标表包、间隙/爬电计算、PCB 几何检查、报告
  design/    Buck/Boost 方程、器件选择、设计规划
  cli.py     powerproof 命令入口
data/parts/       器件入口、初步设计包络、带页码的 curated facts
data/standards/   GB 表包
examples/         设计规格和 400 V 安规夹具
tests/            standards / safety / kb / design 回归
.agents/skills/   Codex 使用说明
```

## 尚未完成

- ngspice 开关级仿真和两级仿真闭环；当前先完成数据手册和安规约束，`DesignPlan` 已预留 `simulation` 字段。
- 将 `DesignPlan.layout_constraints` 写入 `.eprj3` 并生成完整布线；需要接 EasyEDA CLI / `easyeda-eprj3` 后端。
- 用正式复核的 GB 表包替换默认快照，并完成产品类别判定。

## 免责声明

本项目是设计辅助工具，不是安全认证工具。任何量产、认证、隔离或高压设计都必须由有资质的工程师依据正式标准、产品标准和最终 PCB 实测数据复核。

## License

MIT。第三方数据手册、标准和模型遵循各自版权/许可；仓库不提交第三方 PDF 和商业标准正文。

