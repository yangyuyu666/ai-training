# 韵诵千言｜A、B、C、D 真实配音闭环联调清单

2026-12-13 · 供小组联调使用 · 下方未勾选项均待实际验收

**首轮不用等 D 完成页面。** A 可以交付剧本文件，B 运行真实 CosyVoice 服务，C 用命令行读取音频、质检和提交决定。D 同时用演练数据开发页面。A 已导出剧本时，直接走 B 的 `POST /jobs` 路线，A 无需持续在线。

**现在最需要 B 发给 C 的是一个可访问的服务地址和一个新的待审核任务 ID。** C 主动访问 B，B 无需反向调用 C。可在 B 的机器上运行 C，也可在可信局域网内跨机运行。跨机时双方先验证 `GET /health`，不能把自己电脑的 `127.0.0.1` 当成对方地址。

## 1. 本轮目标和现状

`A 输出剧本 → B 真实合成 → C 质检 → B 接收决定并定向重录 → C 复检 → 确认采用版本 → B 导出成品`

| 验收层次 | 已有证据 | 还缺什么 |
|---|---|---|
| 真实音频离线质检 | 《迟到》两版共 9 条候选，去重后 6 段。旁白两段和李四一段建议通过，张三三条短句建议人工听 | 旧任务已完成，历史决定为模拟操作，无法用来验证在线回写 |
| 真实服务闭环 | C 已用 B 的本地队列和预录音频跑通重试与复检。B 已单独用模拟决定测试真实重录 | 在同一个新任务中，由 C 实际回写，B 现场重新推理，C 再检查新 WAV |
| 自动纠错效果 | C 能识别部分漏读、重复、音色偏移，自动策略有次数限制 | 真实错误自然触发自动重试，记录修复前后差异，并由人试听确认。手动触发只证明接口链路 |

## 2. 各成员要提供什么

| 负责人 | 首轮交付与动作 | 依赖及交接 |
|---|---|---|
| A · 剧本 | 发 `scene.json`、`job-v1.json` 和章节 ID。确认角色归属、旁白 ID、台词、情绪和朗读指令。准备一份只改一句指令的 `job-v2.json` | 已有《迟到》文件可先用。若旧请求命中已完成任务，改用 A 新导出的测试项目或有效新版本。第二版在 V1 导出后再提交 |
| B · 合成 | 开启真实 CosyVoice，绑定已建档音色，设置 `require_review=true`，提交任务。发可访问的 B 地址、`job_id`、绑定表、模型版本及缓存情况 | 依赖 A 的剧本。至少留一条 `state=review` 的片段给 C。关闭该任务的模拟审核，保留初版和重录版 |
| C · 质检 | 检查地址、参考音和版本。用 CAM++ 与 SenseVoice 扫描，试听后提交决定，保存回执、复检报告和前后对比 | 依赖 B 的在线任务与音频接口。首轮由 C 作为唯一审核写入方，A 协助确认台词，B 负责合成与导出 |
| D · 前端 | 先按演练数据开发任务进度、候选试听、转写差异、质检建议、审核结果及导出状态 | 可立即开始。接真实数据时需要 A、B、C 地址和任务映射。首轮只读，后续再约定人工审核入口，避免重复提交 |

### 组内交接模板

```text
A 交接｜项目 ID ____　章节 ID ____　剧本版本 ____　角色表及任务文件 ____
B 交接｜服务根地址 ____　job_id ____　require_review=true　待审位置及尝试号 ____
B 确认｜真实合成模型 ____　参考音版本 ____　当前绑定 ____　是否命中缓存 ____
C 回传｜通过 ____ 段　真实重录 ____ 段　待人工 ____ 段　报告及回执位置 ____
D 对接｜前端来源 ____　A/B/C 服务地址已验证 ____　当前审核写入方 ____
```

### 建议的首轮样本

- 快速验证可复用《迟到》的三种绑定。旁白用 `narrator`，张三用 `aishell_ssb1020`，李四用 `aishell_ssb0863`。先在 B 的 `GET /voices` 核实。C11 额外 16 种候选尚待建档，不影响本轮。
- 为测音色，建议 A 再准备旁白加两位角色、每人至少两条约 3～6 秒的完整句子，另保留一条短句测试人工复核。总时长不足 2 秒或有效声音不足 1 秒时，C 不给独立声纹通过结论。
- A 的 `needs_review` 指文字待核，B 的 `require_review` 指生成后的音频需审核。提交前先解决未知角色和有争议的台词。
- 每轮记录 `project_id + chapter_id + script_version + job_id`。A 用 `segment_id` 跟踪改句，B/C 用 `job_id + position + attempt` 定位候选。后两个索引从 0 开始，工作台从 01 显示。跨章保持同一角色的 `character_id`。

## 3. 首轮执行步骤

### ① A 交付，B 建任务

A 可直接发文件，或在 A 的项目目录使用 `python -m scripts.export_b_job 章节ID --base-url http://127.0.0.1:8000 --output data/b-job.json`。新导入项目使用新 ID，勿照搬旧项目的绑定。

B 依次核对以下接口。写操作由 B 在专用联调项目执行。下表使用文件提交方式。若走在线章节接口，可改用 `POST /chapters/{chapter_id}/jobs?expected_version=1` 并填实际版本。该入口要求 A 在提交和导出时可访问，章节已就绪且待核文字已处理。两种方式选一种即可。

若 B 为联调提供了带路径前缀的服务地址，保留完整前缀，后续所有接口路径都追加到该地址。仅通过组内私密渠道交换地址、任务 ID 和报告。

| 方法与路径 | 检查内容 |
|---|---|
| `GET /voices`、`GET /projects/{project_id}/bindings` | 检查现有音色与绑定。缺少时用 `PUT /projects/{project_id}/bindings/{character_id}` 提交 `{"voice_id":"已有音色ID"}` |
| `POST /jobs` | 提交 A 的完整任务 JSON，确认 `require_review=true`。预期 HTTP 202，返回 `job_id`。相同请求可能返回旧任务 |
| `GET /jobs/{job_id}` | 核对任务版本及 `segments[]`。片段进入 `review` 即可检查，不必等整章完成。已 `completed` 的任务不能重新审核 |
| `GET /voices/{voice_id}/preview` | 返回参考原音。保留 `input.voice_id`、`input.voice_snapshot` 以及候选的 `voice_profile_version`、`reference_sha256`，整轮冻结音色档案 |
| `GET /jobs/{job_id}/segments/{position}/candidates/{attempt}` | 返回候选 WAV，核对角色、片段 ID、合成文本和尝试号。旧候选仍可下载 |

### ② C 先只读扫描

在 `member3` 目录打开 PowerShell。需要已安装的依赖、CAM++、SenseVoice 和 B 提供的实际地址。以下输入应来自本轮新任务。

```powershell
$py = '.\.venv\Scripts\python.exe'
$base = (Read-Host 'B 服务根地址，包含 http 和端口').TrimEnd('/')
$job = Read-Host '新任务 job_id'
$db = '.quality/abc-live.sqlite3'
$run = "reports/live/$job"
Invoke-RestMethod -Uri "$base/health"
$task = Invoke-RestMethod -Uri "$base/jobs/$job"
$task.segments | Select-Object position, state, attempt
$scan = "$run/scan-01.json"
& $py -m voice_quality b-scan $job --base-url $base --asr --db $db --output $scan
```

检查 `results[]` 中的 `audio_url`、`quality.identity`、`quality.content_check` 和 `suggestion`。按 `synthesis_text` 核对实际读音，另看 `text` 是否被改动。没有阈值时音色可显示 `uncalibrated`。若结果为空，先检查任务是否仍在生成或已经审核。

### ③ C 提交一次人工确认的决定，B 真正重录

首轮先验证真实回写，**不需要等正式自动阈值标定完毕**。C 试听后，对合格片段提交 `accept`，对需要调整的目标片段提交 `retry`。如果首批全都正常，可约定一条语速对照实验，记录为人工指定重录。

```powershell
$pos = [int](Read-Host '目标片段 position')
$attempt = [int](Read-Host '当前候选 attempt')
$reviewArgs = @('b-review', $scan, '--base-url', $base, '--db', $db,
    '--position', $pos, '--attempt', $attempt)
# 只预览一次语速对照。当前语速已为 0.9 时应改用不同值。
$retryArgs = @('--action', 'retry', '--speed', '0.9', '--reason', '人工指定语速对照')
& $py -m voice_quality @reviewArgs @retryArgs
```

核对输出后，若确实选择重试，执行下一条。**该操作写入 B，并可能消耗 GPU 资源。** 通过、重试和转人工三者只选一个。

```powershell
& $py -m voice_quality @reviewArgs @retryArgs --submit --output "$run/retry-$pos-$attempt.json"
```

- 写回走 `POST /jobs/{job_id}/segments/{position}/review/{attempt}`。提交后核对回执 `status=submitted` 和 B 的 `review_history`。
- 人工重试每次只改 `speed`、`instruction`、`synthesis_text` 中一项。自动策略只调整 `instruction`。初版 `attempt=0`，最多重试两次。
- B 确认目标片段回到 `review` 且尝试号加一，其他片段未被重录。核对新候选 `cache_hit=false`、真实模型运行日志及耗时。若命中缓存，只计为缓存复用测试。保留两次音频哈希，哈希变化本身不足以证明纠错成功。

### ④ C 复检并确认选用版本，B 导出

```powershell
$scan = "$run/scan-02.json"
& $py -m voice_quality b-scan $job --base-url $base --asr --db $db --output $scan
```

对比 `results[].history` 和当前候选的台词差异、CER、相似度、角色差值及听感。复检后要**重新读取当前尝试号**。下面的命令仅预览通过决定，试听确认后在末尾加 `--submit`，并用 `--output` 将回执另存为新文件。

```powershell
$pos = [int](Read-Host '要通过的 position')
$attempt = [int](Read-Host '该片段当前 attempt')
& $py -m voice_quality b-review $scan --base-url $base --db $db --position $pos --attempt $attempt --action accept --reason '已人工试听核对'
```

- 若选历史版，保留当前 `--attempt`，另加 `--selected-attempt 0` 等实际历史编号。报告必须包含所选候选。未确认的片段使用 `--action manual` 并说明原因。进入 `manual` 后用包含该候选的原报告人工 `accept`，勿误用空扫描。
- 对其余待审片段逐条处理。B 在 `completed` 后通过 `GET /jobs/{job_id}/export/wav` 和 `GET /jobs/{job_id}/export/mp3` 导出。试听整章并核对顺序、角色和最终选中的版本。
- V1 导出后，A 只修改一句，保留稳定片段 ID，B 提交完整 V2。核对变更片段重新合成，未更改且缓存条件相同的片段复用。另存 V2 的 `job_id`、报告与音频。

## 4. 第二轮验证自动重试

使用另一个新待审任务。C 先用真实多情绪合成样本和人工标签复核阈值。`reports/calibration/thresholds.json` 仅供预览，不能与 `--submit` 或手填阈值混用。未得到可用阈值前继续人工审核。

```powershell
# 更新 $job 和 $run，沿用上文的 $py、$base 和 $db
$job = Read-Host '自动审核测试任务 job_id'
$run = "reports/live/$job"
if (-not $env:C_SELF_MIN -or -not $env:C_MARGIN_MIN) { throw '请先设置本组已验证的两项阈值' }
$limits = @('--self-min', $env:C_SELF_MIN, '--margin-min', $env:C_MARGIN_MIN)
& $py -m voice_quality b-auto $job --base-url $base --db $db @limits --output "$run/preview.json"
```

两项环境变量应由 C 填入本组验证过的数值。预览只扫描一次。确认预览、任务和阈值后才执行下方写入命令。不要同时运行人工审核脚本。

```powershell
& $py -m voice_quality b-auto $job --base-url $base --db $db @limits --max-retries 2 --timeout-seconds 900 --output "$run/auto.json" --submit
```

验收查看 `rounds`、`receipts`、`retry_count` 和 B 的实际候选。若本轮没有自然触发重试，记录为“自动扫描已验证，自动重试待验证”。对每条重试分开记录“已真实重录”和“听感或内容确有改善”。短句、疑似串角、单字识别差异及证据冲突优先交人工。

## 5. D 的并行接入和后续依赖

D 可以先在 `member3` 下启动 `python scripts/serve_demo.py` 查看演练报告。接真实任务时，C 可另开终端运行下列命令，读取本轮同一份报告库。

```powershell
& '.\.venv\Scripts\python.exe' -m voice_quality serve-reports --db .quality/abc-live.sqlite3 --port 8002 --origin http://localhost:5173
```

默认只监听本机。跨机时在可信网络用 `--host` 指定 C 的局域网地址，`--origin` 填 D 的实际网页来源。D 端还需能访问 B 的音频地址。

| 尚未完成的工作 | 负责人及依赖 | 验收依据 |
|---|---|---|
| 正式页面联通 | D 对接 A 的剧本、B 的实时任务与 C 的只读报告 | 显示真实任务、候选对听、建议与已提交审核。C 的 `GET /api/quality/jobs/{id}/segments` 返回已归档数据，运行中以 B 为准 |
| 人工审核入口 | D、B、C 约定单一写入方及回执同步 | 同一候选只有一次有效处理，不将本地笔记或模型建议当作审核回执 |
| 多情绪标定与自动纠错效果 | A 提供多种上下文，B 留存原始与重录 WAV，C 组织盲听和独立测试 | 分开统计误报、漏报、重试改善和转人工数量。记录样本量及失败案例 |
| 短句与跨章验证 | A 提供连续章节和稳定角色 ID，B 固定参考音，C 建档 | 区分真实换声、串角与情绪变化。当前六章数据是受控演练 |
| 智能选声接入 | C 导出建议，B 核验声音档案，D 提供试听与确认 | 核对 `voice_id`、项目角色 ID、版本和参考哈希。新增音色建档后才可合成 |
| 情绪、语调和重音评价 | C 设计评价方法，A 给出表达目标，B 提供同句多版 | 现阶段由人试听。CER 为 0、声纹达标也不能证明情绪或重音正确 |

## 6. 验收记录与异常处理

- [ ] A、B、C 的项目、章节、角色、片段和版本一致。
- [ ] 新任务包含真实合成，C 能下载参考音、当前候选及历史候选。
- [ ] B 收到 C 的至少一次通过和一次定向重试，目标片段真实重录且有复检记录。
- [ ] 人工确认选用版，B 完成整章导出。V2 的修改与缓存复用已单独核对。
- [ ] 另一个任务完成自动决策、真实重试和复检。未触发时此项保持未勾选。
- [ ] D 在页面展示同一任务的实际审核状态和最终音频。

| 任务与版本 | 片段 ID / 位置 | 尝试号前后 | 触发方与原因 | 缓存与耗时 | CER / 声纹前后 | 听感与采用版 | 证据位置 |
|---|---|---|---|---|---|---|---|
| 待填 | | | | | | | |

遇到 HTTP 409 先刷新任务和候选。超时或回执不明时先查 B 的审核历史，避免重复提交。参考哈希或版本不符时停止回写并联系 B。角色归属错时回到 A 修订。报告、音频及数据库仅在组内留存，公开仓库不提交真实任务材料。

同目录补充说明包括 `C模块联调说明_发B.md`、`自动质检与重试.md`、`C模块质检接口_发D.md` 和 `C11智能选声.md`。
