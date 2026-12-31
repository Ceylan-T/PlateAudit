# PlateAudit

[English](README.md) | **简体中文**

**面向孔板实验数据的只读、离线一致性检查工具。** 在解读测量结果之前，核对实验计划、实际执行记录和观测数据。不调用模型 API、不联网、不连接仪器，也没有第三方运行时依赖。

普通的表连接操作可能把数值合理的读数悄悄归到错误的孔板。PlateAudit 按规范化标识符关联数据，同时报告不匹配的两侧记录，并提供原始输入行证据及文件 SHA-256 哈希。它不会自动修复、重新映射或修改源记录。

## 归档质量工作台

批量审计独立保留的归一化 CSV 三元组。内容完全相同的三元组去重；不同快照包含相同 run/plate 标识时明确提示重叠。

```bash
python -m plateaudit batch \
  --triple examples/clean/plan.csv examples/clean/execution.csv examples/clean/observed.csv \
  --triple examples/wrong-plate/plan.csv examples/wrong-plate/execution.csv examples/wrong-plate/observed.csv \
  --format html > archive.html
```

在本地浏览器打开 `archive.html`（此合成示例预期退出码 1）。工作台展示问题代码 × 快照热力表，点击非零数字即可筛选对应源证据，也可组合快照、问题代码和文本筛选条件。展开各快照查看覆盖率、run/plate 分类计数和原始文件指纹。不指定 HTML 时输出 JSON（`plateaudit.archive-report.v1`）。

- 快照按输入顺序排列，而非实际时间。SHA-256 三元组完全相同，即使文件名不同也只统计一次；不同快照保留原始输入位置。不同三元组中重叠的 run/plate 标识会提示，不计为独立运行。问题累计为快照级实例数，不是发生率。
- 按角色分别统计唯一归一化键及重复键歧义。
- 每个计划测量键先区分重复计划，否则区分回执缺失、歧义、成功、跳过或失败。仅在计划键唯一且成功回执唯一时，区分观测缺失、重复观测、空白和非空值。非空字段不代表数据正确。不推断、不填补、不修改数据。
- 各快照均执行原有完整审计，并保留原问题和源文件行证据。某问题代码计数为 0 不保证覆盖完整。此归档模式仅接受归一化 CSV；如需宽表导入来源验证，先使用单次审计命令验证。
- 整批使用同一几何尺寸（默认 96 孔，需要时使用 `--plate-size 384`）。限制：最多输入 64 个三元组、64 MiB 原始数据及 100,000 条记录，输出上限 64 MiB。重复导入仍计算在输入限制内。

退出码 **0**：已审计快照均无发现；**1**：有发现；**2**：输入无效。重复导入和重叠仅为提示信息。报告包含原始标识、文件名、摘要及行证据，请保留在本地或仅与有权限者共享。

## 归档文件字节完整性核验

对账通过并不能保证之后的归档 CSV 未被修改。为明确列出的文件三元组
生成清单，将清单独立保留，之后核对列出的原始字节，不修改文件。
这是本地完整性检查，并非签名或证书。SHA-256 摘要遵循
[安全散列算法标准](https://csrc.nist.gov/pubs/fips/180-4/upd1/final)。

在仓库根目录的 POSIX Shell 中运行以下示例：先把已有的合成示例复制到
新建临时目录，仅在**一次性副本**尾部追加一个换行符，原始示例保持不变。
如果 Shell 遇到非零退出码就停止，请逐条执行。

```bash
demo="$(mktemp -d)"
demo="$(cd "$demo" && pwd -P)"
mkdir "$demo/archive"
cp examples/clean/plan.csv examples/clean/execution.csv examples/clean/observed.csv "$demo/archive/"
python -m plateaudit archive seal --root "$demo/archive" \
  --triple plan.csv execution.csv observed.csv > "$demo/manifest.json"
python -m plateaudit archive verify --root "$demo/archive" \
  --manifest "$demo/manifest.json" --format html > "$demo/verified.html"
printf '\n' >> "$demo/archive/observed.csv"
python -m plateaudit archive verify --root "$demo/archive" \
  --manifest "$demo/manifest.json" --format html > "$demo/changed.html"
printf 'Demo files: %s\n' "$demo"
```

在打印的临时目录打开 `verified.html`、`changed.html`。
初次核验退出码为 **0**，字节改变后退出码为 **1**，并指出观测 CSV 副本
与清单不符。示例只改变归档副本，不修改原始数据及保存的清单。
即使改动不影响解析后的值，也会改变原始字节摘要。

- Seal 在一个 `--root` 下接收一个或多个明确指定的
  `--triple RELATIVE_PLAN RELATIVE_EXECUTION RELATIVE_OBSERVED`，
  使用同一套现有坐标规格（`--plate-size 96` 或 `384`）。
  每个路径为根目录下的相对 POSIX 路径，不猜测文件名。
  清单格式为 `plateaudit.archive-manifest.v1`。请使用独立访问权限保管，
  不把可被任意编辑的清单视为可信时间戳或签名。
- Verify 读取指定清单和根目录，不搜索、不修复文件。核对**已列出**
  角色及路径的文件字节，报告匹配、缺失或改变的证据。默认 JSON 格式
  `plateaudit.archive-verification.v1` 或独立 HTML 报告均为只读，
  未列出的文件不在核验范围内。不重新执行对账或宽表导入溯源核验。
- Seal 退出码 **0** 表示清单生成成功，即使其中记录的对账存在发现。
  Verify 退出码 **0** 表示列出文件全部匹配；**1** 表示缺失或不匹配；
  **2** 表示输入无效、不安全、不可读或参数有误。均不能证明源文件真实、
  测量有效或物理操作成功。
- 安全读取要求 POSIX 描述符相对打开及禁止跟随链接能力（已在 Linux
  测试；Windows 不支持；macOS 尚未测试）。拒绝路径祖先或末端的符号链接、
  硬链接、inode 别名、特殊文件、不安全相对路径及可检测的并发变化。
  使用真实绝对根路径（macOS 的 `/tmp` 和 `/var` 可能是符号链接）。
  最多 4,096 个相对路径，各不超过 4,096 字符，文件总量 64 MiB，
  清单输入 1 MiB。不保证目录原子快照。
- 不要在归档正在被修改时核验。只使用获授权的本地目录及可信清单。
  输出可能包含私有路径、标识或指纹，请妥善保管。Shell 重定向可能覆盖文件，
  示例使用新建目录避免意外覆盖。

## 跨快照对比

比较独立保存的两组三份计划、执行和观测 CSV，不修改原始文件：

```bash
python -m plateaudit compare \
  --baseline-plan examples/clean/plan.csv \
  --baseline-execution examples/clean/execution.csv \
  --baseline-observed examples/clean/observed.csv \
  --plan examples/wrong-plate/plan.csv \
  --execution examples/wrong-plate/execution.csv \
  --observed examples/wrong-plate/observed.csv \
  --format html > snapshot.html
```

在本地浏览器打开 `snapshot.html`；此合成示例预期退出码为 1。可按文件角色和文本筛选变化。不使用 `--format html` 时输出 JSON（`plateaudit.snapshot-diff.v1`）。如果两份快照均为 384 孔，添加 `--plate-size 384`。对两份快照均进行原有完整输入校验和审计。

- 按归一化后的 run、plate、well、channel、read_index 精确匹配（执行按孔匹配）。不同 run 或 plate 不合并。忽略坐标别名、行顺序差异，不推断或自动修正标识。
- 针对变化键列出所有适用变化及两侧记录，并包含原 CSV 记录结束行。新增、移除、重复键歧义分别报告；即使重复记录没有改变，也不任意配对。
- 样本元数据、执行状态和观测数值分别比较。以精确的有限十进制数比较，不使用浮点近似或四舍五入；例如 1.0 和 1.00 数值相同但表示形式不同。空白不是零。
- 按问题代码和归一化标识比较问题条数，附两侧证据。问题条数下降不代表已解决（记录可能缺失）。保留两侧文件指纹和原始审计问题数。
- 可在各侧验证宽表导入来源：基线使用 `--baseline-provenance`、`--baseline-raw-source`、`--baseline-import-manifest` 三个参数；当前使用 `--provenance`、`--raw-source`、`--import-manifest` 三个参数。各侧三个参数必须同时提供。验证成功的观测变化记录包含重新生成的原始单元格定位信息。

退出码 **0**：未发现变化或歧义键（不代表原审计无问题）；**1**：检测到变化、歧义键或审计问题条数变化；**2**：输入错误、来源验证失败或参数无效。报告含原始标识、数值、证据，请本地妥善保存。这是数据一致性工具，不做科学解读或数据修正。

## 快速开始

需要 Python 3.10 或更高版本。在仓库根目录直接运行，无须安装：

```bash
python -m plateaudit --plan examples/clean/plan.csv --execution examples/clean/execution.csv --observed examples/clean/observed.csv
# PlateAudit: clean (0 findings)
python -m plateaudit --plan examples/wrong-plate/plan.csv --execution examples/wrong-plate/execution.csv --observed examples/wrong-plate/observed.csv
# 报告 missing_read、unplanned_read、read_after_skipped 和样本标识不一致
```

添加 `--format json` 可获得机器可读结果；使用 `--plate-size 384` 可指定 384 孔板坐标。退出码：**0** 未发现不一致；**1** 发现对账问题；**2** 输入格式错误或命令参数无效。退出码 0 仅表示本次对账一致，**并不**证明实验成功、仪器已校准或数据具有科学有效性。明确跳过且没有读数的孔位可以是一致的；执行失败的孔位始终会被报告。

也可以在克隆或解压的项目目录中运行 `python -m pip install .`，随后使用 `plateaudit` 命令。当前版本尚未发布到 PyPI。

## 可视化报告

生成独立的 HTML 报告（下列示例预期返回退出码 1）：

```bash
python -m plateaudit --plan examples/wrong-plate/plan.csv --execution examples/wrong-plate/execution.csv --observed examples/wrong-plate/observed.csv --format html > report.html
```

在浏览器打开 `report.html`。按 Run 与 Plate 分组生成对应尺寸的孔板图，明确区分**存在问题**、**未发现问题**、**已跳过**和**无数据**四种状态。点击有记录的孔位，可跳转到逐行显示计划、执行记录、观测读数、问题代码及证据的表格。报告汇总问题数量和输入文件的 SHA-256 指纹。

不使用 JavaScript、外部字体、跟踪分析或其他网络资源，所有源记录文本均进行 HTML 转义。HTML 包含原始样本和数值字段，请保存在本地，或仅向经过授权的人员分享。原有文本、JSON v1 格式以及退出码保持不变。

## 宽表 CSV 导入与原始单元格溯源

如果数据采用宽表格式（每个孔位一行，多个显式映射的测量列），请在对账**之前**进行规范化。导入器不会读取计划或执行记录：观测数据的 Run 和 Plate 标识必须来自导出文件本身，或独立获取的 manifest（清单）值。不要从实验计划复制这些标识来强行匹配文件。

```bash
python -m plateaudit normalize-wide --input examples/wide/source.csv --manifest examples/wide/manifest.json --out-dir imported
python -m plateaudit --plan examples/wrong-plate/plan.csv --execution examples/wrong-plate/execution.csv --observed imported/observed.csv --format html > report.html
# 预期退出码为 1：实际数据来自 P2，而非计划中的 P1。
```

新输出目录包含 `observed.csv`（兼容现有对账功能）和 `provenance.json`（来源追踪文件）。导入器在创建目录之前验证完整输入，且不会覆盖现有输出路径。输入文件保持不变；溯源信息有误或文件写入失败均返回 2，而非成功。若写入失败，请先检查可能产生的部分文件，再使用新的输出路径。

### Manifest 数据契约（`plateaudit.wide-import.v1`）

- `plate_size`：96 或 384；`well_column`：源文件中对应井位的准确列名。
- `identity`：`run_id` 和 `plate_id` 都必须指定 `{"column": "header"}`、`{"value": "independent identifier"}`，或同时指定两者（每条记录中必须一致）。缺失或冲突的标识将被拒绝，不自动推断、猜测或从计划填充。
- `measurements`：明确列出 `{"column": "header", "channel": "x", "read_index": 1}`。源列与 channel/read_index 组合均必须唯一。包括零值和空白在内的所有测量值均保留，按原始列顺序处理。
- 可选 `sample_column`：独立观测的样本标识。缺少该字段或值为空时，规范化后的样本标识保持空白。
- 可选 `ignore_columns`：明确列出不导入的列。每个源文件列必须且只能分配一次，避免静默丢弃未映射的测量值。

来源追踪文件使用 `plateaudit.import-provenance.v1` 模式，通过 SHA-256 精确标识原始文件、manifest 和规范化文件的字节内容。规范化 CSV 中每条记录的结束行关联到原始数据记录号（从 1 开始，不包含表头）、原始物理记录结束行、原始孔位、原始列名、从 1 开始的列号，以及 Run/Plate 标识的来源（导出文件或独立清单值）。跨越多行的源记录使用其物理结束行定位，而非逻辑记录编号。默认 JSON v1 对账不会自动载入该来源追踪文件。依赖原始单元格位置之前，请使用下方的可选验证。

### 验证问题证据，追溯到原始导出文件

完成上述示例导入后，使用三份原始文件重新验证导入过程，而不是直接相信来源追踪文件中声明的哈希值或位置：

```bash
python -m plateaudit --plan examples/wrong-plate/plan.csv --execution examples/wrong-plate/execution.csv --observed imported/observed.csv --format html --provenance imported/provenance.json --raw-source examples/wide/source.csv --import-manifest examples/wide/manifest.json > verified.html
```

三个溯源参数需要同时提供。PlateAudit 使用提供的原始 CSV 和 manifest 的精确字节重新运行导入，逐一比较来源追踪文件的字段与单元格映射，将重建后的 CSV 哈希与本次对账的 CSV 哈希核对，并验证每条观测记录恰好对应一个原始位置。原始 CSV 和 manifest 的文件名需与导入时记录的文件名一致。数据不匹配、溯源文件被篡改或过期、原始文件变动、孔板规格不一致，均视为输入错误（退出码 2，不生成报告）。不会重写任何文件。

验证通过后，HTML 中的观测与问题显示原始记录结束行及列；文本报告也为问题证据显示原始位置。使用相同参数并指定 `--format json` 可得到 `plateaudit.report.v2`，包含经过验证的导入元数据，并为每条观测证据添加 `raw_cell` 字段。不提供这些参数时，默认 JSON v1 及原有文本/HTML 输出保持不变。验证证明的是可复现性，**不**证明数据来源真实、清单内容可信或实验具备科学有效性。

这是显式配置的通用适配器，而非针对某种专有仪器格式的解析器。它无法证明原始数据或清单本身真实，因此独立标识与严谨的来源追踪仍然十分重要。

## 三类输入数据契约

所有文件均为 UTF-8 CSV（可含 BOM），具备表头，每条记录对应一行。所有示例都是虚构数据。

| 文件 | 必填列 | 主键 |
| --- | --- | --- |
| Plan（实验计划） | run_id, plate_id, well, sample_id, channel, read_index | run_id + plate_id + well + channel + read_index |
| Execution（执行记录） | run_id, plate_id, well, sample_id, status | run_id + plate_id + well |
| Observed（观测数据） | run_id, plate_id, well, channel, read_index, value | run_id + plate_id + well + channel + read_index |

- 除孔位标签及读数序号之外，标识符区分大小写，且必须是非空、无首尾空白的可打印字符串。孔位坐标校验后进行规范化：A1、a01、A01 等价；read_index 为正整数，1 与 01 也等价。
- 每次对账使用统一孔板规格：96 孔（A–H，1–12），或者 384 孔（A–P，1–24）。其他规格需要未来的适配器支持。
- Plan 定义预期测量。同一孔位可以包含多个测量通道或读数序号，但必须具有一致的样本 ID。
- Execution 要求每个孔位一条最终执行回执：success（成功）、skipped（跳过）或 failed（失败）。缺少回执并不等于跳过。如存在重试，应在上游合并为一条最终记录。
- Observed 中的 value 为有限十进制数或空白，不进行插补。可选的 `sample_id` 缺失时，表示无法独立核对观测样本。额外列将被忽略。行结构错误、无效坐标或非法数值会产生输入错误，而非返回部分成功。

在虚构的错板示例中，P1 和 P2 均有 A01 孔，但 x 通道读数被归到了错误孔板。尽管数值看起来合理，报告仍会指出 P1 缺失的预期读数和 P2 未计划的读数。

## 对账报告

`plateaudit.report.v1` 包含 status、issue_count、plate_size、每个输入文件的名称/哈希/记录数量，以及稳定排序的 issues 数组。每条发现包含问题代码、规范化标识、说明及来源证据（输入角色、原始孔位标签、CSV 记录的物理结束行。含换行符的带引号字段可能跨越多行）。输入文件始终保持不变。规范化后发生重复的键会被报告，而非随意选取其中一行。

| 问题代码 | 含义 |
| --- | --- |
| duplicate_plan / duplicate_execution / duplicate_observed | 同一规范化标识出现多次。 |
| inconsistent_plan_sample | 同一孔位的不同通道或读数序号对应的计划样本不一致。 |
| missing_receipt / unplanned_execution | 缺少最终执行回执，或存在非计划的执行记录。 |
| execution_failed / execution_sample_mismatch | 执行失败或执行样本不一致。 |
| missing_read / unplanned_read | 执行成功但缺少预期读数，或出现未计划的读数。 |
| read_without_receipt / read_after_skipped / read_after_failed | 观测数据没有有效的成功执行回执。 |
| blank_read | 数值缺失，与真实零值不同。 |
| observed_sample_mismatch / observed_execution_mismatch | 观测样本 ID 与计划或执行记录不一致。 |

本工具检查供给数据之间的一致性，而非证明数据真实性。如果孔板在所有记录中被一致地错误标记，且没有独立标识证据，则无法检测。它不推断孔板旋转，不自动纠正名称，不认证仪器，不处理厂商专有导出文件，也不评估临床或生物学有效性。报告含有标识符，应与源记录同等谨慎地处理。对于下游自动化，推荐使用 JSON 输出；在作出决策前务必检查问题报告。

## 开发与测试

```bash
python -m unittest discover -s tests -v
```

测试覆盖孔位别名规范化、跨孔板与 Run 隔离、多通道/多次观测、重复记录、缺少回执、失败/跳过状态、样本错配、空白与零值区分、非法输入、错板证据、真实 CLI 的退出码与只读契约、HTML 孔板几何与多板隔离、证据链接、输出确定性、不可信文本转义、宽表导入的独立标识、原始单元格定位、清单冲突、禁止覆盖输出、可复现的原始单元格证据链接，以及拒绝过期或篡改的溯源信息。当前在 Python 3.12 完成本地验证，CI 配置覆盖 Python 3.10–3.13。

## 相关项目

[PlatePlan](https://github.com/jensenlab/PlatePlan) 和 [PlateEditor](https://github.com/vindelorme/PlateEditor) 专注孔板布局及数据处理。[MTPHandler](https://github.com/FAIRChemistry/MTPHandler) 和 [Parsley](https://github.com/ec363/parsleyapp) 专注数据解析与丰富。PlateAudit 的重点是计划、执行和观测数据的三方一致性检查，可与这些工具的规范化数据配合使用。本项目未捆绑这些项目的代码或数据。

这是一个使用 AI 辅助开发的早期独立项目，仅包含虚构示例。未声称经过真实仪器或实验性能的人工验证。采用 [MIT 许可证](LICENSE)。
