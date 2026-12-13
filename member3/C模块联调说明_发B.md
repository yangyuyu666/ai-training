# 韵诵千言 · C 模块联调说明

C 通过 HTTP 主动读取 B 的任务。B 继续负责合成、排队和保存候选，无需调用 C 服务。联调只需提供 C 能访问的 B 地址和一个开启 `require_review` 的任务 ID。建议先用旁白加两人对白，每个角色至少一句 3～6 秒的完整台词，期间固定声音档案。

自动审核流程、上限和历史候选选择见 [自动质检与重试](自动质检与重试.md)。[隔离演练记录](reports/auto_review.json) 中有 3 次自动重试和 7 条回执。以下为独立的基础接口验收。

## 目前验证到哪一步

在隔离的临时数据库中运行了 B 的 FastAPI、任务队列、候选下载和审核接口。合成器替换为录音回放，使用 B 仓库的 `demo/four-voice-baseline.mp3`，按 `baseline-results.json` 中的四个时长和导出时的 250 ms 间隔切分。各段重新编码为 24 kHz 单声道 PCM16 WAV，参考使用 B 的四份 AISHELL-3 原始录音。C 校验参考版本和文件 SHA-256 后用 CAM++ 在 CPU 上计算余弦相似度。

| 待测角色 | 参考 001 | 参考 002 | 参考 003 | 参考 004 | 目标分数减最高其他分数 |
|---|---:|---:|---:|---:|---:|
| char_001 · ssb1020 | **0.781** | 0.150 | 0.091 | 0.078 | 0.631 |
| char_002 · ssb0590 | 0.139 | **0.850** | 0.003 | 0.077 | 0.711 |
| char_003 · ssb0863 | 0.130 | 0.020 | **0.669** | -0.068 | 0.539 |
| char_004 · ssb1593 | 0.082 | 0.085 | 0.020 | **0.680** | 0.595 |

四段台词各自得分最高的参考均与绑定角色一致。样本只有同一句话的四种声音，且经过 MP3 导出和切分，不能据此确定阈值或估算系统准确率。当前四段均建议人工复核。

### 内容识别实测

四段样音的台词都是“你明明答应过我，为什么还要骗我！”。每段规范化后 14 字，SenseVoice 四次转写均与原文一致，总计 56 字、0 次编辑，样本 CER 为 0%。这项结果仅覆盖本次同句回放。

另用第一段配音做了三种受控测试，均进入人工复核。以下差异由测试脚本刻意构造，不能归因于原版合成。详见[逐字差异记录](reports/content_demo.json)。

| 测试方式 | 实际定位结果 | CER |
|---|---|---:|
| 只改预期文本，录音不变 | 预期“瞒”，识别为“骗” | 7.14% |
| 移除音频末尾约三分之一 | 转写缺少“还要骗我” | 28.57% |
| 在 250 毫秒停顿后再播放同一句 | 多出 14 字，标记整句重复 | 100% |

测试脚本向本地隔离任务发送了模拟人工决定，覆盖通过、定向重试、转人工和人工确认。只要求位置 1 将语速改为 0.9，四个片段最终分别保留 **1、2、1、1** 个候选，第二段的新旧录音均能下载。回放器记录了变更参数，两次返回相同录音。仍需在 B 的实际 CosyVoice 环境确认语速变化、原始候选音质和跨机访问。

[完整质检报告](reports/b_replay_scan.json) · [决定回执与验证结果](reports/b_replay_summary.json)

## 交换字段与决定

- `GET /jobs/{job_id}` 只评估 `state=review` 且候选 `attempt` 与片段当前值相同的记录。按 `job_id + position + attempt` 对齐，两个索引均从 0 开始。其他角色尚在生成时，通过 `input.voice_snapshot` 获取参考版本和哈希。
- `GET /voices` 核对当前版本，`GET /voices/{voice_id}/preview` 获取参考原始字节。目标录音哈希或版本不符时停止该条评估，不提交决定。其他角色参考缺失时标明比较不完整。
- `GET /jobs/{job_id}/segments/{position}/candidates/{attempt}` 下载 WAV。报告分别保留原台词 `text` 和合成输入 `synthesis_text`。音色分数见 `quality.identity`，内容检查见 `quality.content_check`。时长不足 2 秒或能量活动不足 1 秒时，身份状态为 `insufficient_audio`，分数为 `null`。
- `POST /jobs/{job_id}/segments/{position}/review/{attempt}` 只提交动作、理由和可选调整项。提交前再次检查任务、候选、音色版本、参考及候选音频哈希。遇到 HTTP 409 会刷新任务并停止，不重复提交。

| 场景 | 本轮决定示例 |
|---|---|
| 人工试听确认音色和台词均正确 | `{"action":"accept","reason":"人工试听确认音色和台词正确"}` |
| 人工确认语速过快，且还有重试次数 | `{"action":"retry","reason":"试听语速过快","speed":0.9}` |
| 短句证据不足、角色归属可疑或重试耗尽 | `{"action":"manual","reason":"短句证据不足，请人工复核"}` |

SenseVoice 按 `synthesis_text` 核对实际合成内容。原剧本 `text` 另存为 `quality.expected_text`。两种文本规范化后仍有区别时，标记 `script_changed` 并转人工，有转写时附 `quality.script_check` 供对照。参考音的转写不参与候选校对。查看 `quality.content_check.transcript`、`differences` 和 `possible_repeat` 定位差异。CER 为编辑字符总数除以规范化合成文本字数。未加 `--asr` 时状态为 `not_run`，CER 为 `null`。短句可返回 `diagnostic_only=true` 的转写及 CER，仅供试听。

《迟到》两版离线报告按 `job_id + position + attempt` 逐条记录，见 [复测步骤](README.md#迟到离线联调)。历史快照禁止回写。在线联调请用新任务，开启 `require_review=true` 并提供双方可访问的 B 地址。

音色阈值未标定时 `identity.status=uncalibrated`，建议人工复核。只有同时达到调用者指定的音色阈值且规范化转写与原文一致，才会建议通过。`b-scan` 只读，`b-auto --submit` 在给定阈值后可自动发送决定。单字差异可能来自识别误差，请试听确认。原文说话人归属有误时请 A 修正剧本。

## 实际联调命令

在 `member3` 目录的 PowerShell 中执行。以下示例使用同机地址，跨电脑时替换为 B 提供的可访问地址。将任务 ID 替换为实际值。

```powershell
$python = '.\.venv\Scripts\python.exe'
$base = 'http://127.0.0.1:8001'
$job = '替换为B返回的任务ID'
$report = "reports/live/$job-scan-01.json"
& $python -m voice_quality b-scan $job --base-url $base --asr --output $report
```

每次只读取一次任务快照。若 `results` 为空，检查任务是否仍在合成或已处理。打开报告中的 `audio_url` 试听，核对 `position` 和 `attempt`。以下命令分别演示三种人工决定，默认只预览。按实际试听结果选择对应命令，确认后在末尾加 `--submit` 才会写回 B。

```powershell
& $python -m voice_quality b-review $report --base-url $base --position 0 --attempt 0 --action accept --reason '人工试听确认音色和台词正确'
& $python -m voice_quality b-review $report --base-url $base --position 1 --attempt 0 --action retry --speed 0.9 --reason '试听语速过快'
& $python -m voice_quality b-review $report --base-url $base --position 2 --attempt 0 --action manual --reason '短句证据不足'
```

重试只允许更改 `--speed`（0.5～2.0）、`--instruction`、`--synthesis-text` 其中一项，且新值应与当前设置不同。到 `attempt=2` 时重试请求转为人工。B 的 `manual` 状态可用原报告人工确认通过。重试后请再次扫描，另存新报告，确认仅目标片段的尝试号增加。实际任务报告建议保存在 Git 忽略的 `reports/live/` 目录。

## 离线复现

在 Windows 上准备好 C 的开发依赖、CAM++ 和 SenseVoice 权重后运行。首次运行请在 `member3` 下依次执行 `scripts/prepare_assets.py` 和 `scripts/prepare_sensevoice.py`。脚本使用 B 的服务源码、演示音频和参考目录，启动进程内测试客户端，无需启动端口或加载 CosyVoice。仅在临时目录建立测试队列。

```powershell
# 完整仓库中的 B 和 C 是相邻目录
& '.\.venv\Scripts\python.exe' scripts/run_b_replay.py --member2 ../member2
```

回放报告中的 `http://testserver` 只在测试进程内有效，实际联调需重新获取在线任务的报告。
