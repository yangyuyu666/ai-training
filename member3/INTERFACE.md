# C 模块接口说明

给 D 的质量报告 API 使用 `/api/quality/jobs`，详见[质检查询接口和示例](C模块质检接口_发D.md)。下方描述单片段质量报告及 B 服务的决策协议。

本模块支持本地 Python 函数、JSON 文件和 B 的 HTTP 接口。线上由 C 主动查询 B，使用 `b-scan` 只读质检、`b-review` 预览或提交人工决定。字段映射、示例和命令见 [C 模块联调说明](C模块联调说明_发B.md)。下文介绍本地调用和单段质量报告。

## B 提供的输入

以下相对路径在 CLI 中均以请求 JSON 所在目录为基准。函数调用时直接传入可读取的路径。

```json
{
  "segment_id": "chapter01_001",
  "character_id": "char_001",
  "expected_text": "你为什么骗我！",
  "voice_profile_version": "voice_001_v1",
  "audio_path": "../generated/chapter01_001.wav",
  "references": {
    "char_001": ["../voices/char001_ref1.wav", "../voices/char001_ref2.wav"],
    "char_002": ["../voices/char002_ref1.wav"]
  }
}
```

`segment_id` 用于关联 A 的台词与 B 的音频。`character_id` 必须出现在 `references` 中，每个角色对应非空路径列表。`expected_text` 与 `voice_profile_version` 允许缺省，建议正式联调时提供。

B 保留其 CosyVoice 提示特征，本模块自行提取 CAM++ 特征。跨机器时通过候选和参考录音下载接口读取音频，不需要共享本地路径。

## Python 入口

```python
from voice_quality.embedder import CampPlusEmbedder
from voice_quality.evaluator import evaluate_segment

embedder = CampPlusEmbedder()  # 一个 Worker 中复用，避免每段重新加载
report = evaluate_segment(
    audio_path="generated/clip.wav",
    character_id="char_001",
    references={"char_001": ["voices/char001.wav"],
                "char_002": ["voices/char002.wav"]},
    embedder=embedder,
    segment_id="chapter01_001",
    voice_profile_version="voice_001_v1",
)
```

## D 可展示的输出

| 字段 | 含义 |
|---|---|
| `schema_version` | 当前报告结构版本 |
| `segment_id` / `character_id` | 台词及目标角色 |
| `model` | 模型版本、权重哈希、架构提交、前处理版本和运行设备 |
| `audio` | 时长、采样率、能量、削波提示和有效性检查 |
| `reference_audio` | 每条角色参考的检查结果及缓存状态 |
| `identity.status` | 本次身份检测状态，见下表 |
| `identity.self_similarity` | 目标角色原始余弦相似度，允许负数 |
| `identity.reference_scores` | 候选与所有角色参考的相似度 |
| `identity.margin` | 目标分数与最高其他角色分数之差 |
| `identity.role_confusion_checked` | 是否有其他角色可供混淆比较 |
| `identity.reasons` | 无阈值、分数不足或其他人工复核原因 |
| `content_check.status` | 内容校对状态，详见下文 |
| `retry_suggestion` | 重生成建议、已重试次数、剩余次数 |
| `elapsed_seconds` | 当前调用耗时，缓存命中会显著缩短 |

分数不可直接显示成“正确率”或百分比置信度。完整真实示例见 `reports/quality_report.json`。

| 身份状态 | 页面建议显示 | 处理方式 |
|---|---|---|
| `uncalibrated` | 已测量，待标定 | 展示分数，人工复核 |
| `insufficient_audio` | 音频证据不足 | 补充录音或人工试听，分数为 null |
| `needs_review` | 音频质量待复核 | 人工检查输入异常 |
| `identity_flagged` | 疑似音色异常 | 按建议核对配置或重生成 |
| `identity_pass` | 音色检查通过 | 内容质量仍需独立复核 |

## 短句辅助复核

扫描 B 任务或分析两版离线包时，若音频无法独立判定音色，查看 `quality.short_context`。单条 `evaluate_segment` 没有任务历史，沿用独立判断。建议在 `b-scan` 启用 `--asr`，并通过 `--threshold-file reports/calibration/thresholds.json` 只读预览。缺少参考音时优先排查参考音错误。

短句须长 0.8 秒至不足 2 秒、能量活动至少 0.5 秒且无疑似削波。当前模型只在单个任务内聚合，不跨任务、跨版本或跨声音档案混用。候选池按剧本位置取前文。已通过的早期片段会按需重新下载并检查，线上每次查找最多回看最近 8 条已通过的同角色片段。当前批次已测量、建议通过的前文也可以参与。离线包只用每个较早位置最后一版候选。

从候选池选取 2 至 5 条可独立判音色、内容一致、没有剧本改动和削波的同角色录音。按位置、片段 ID、WAV 哈希和规范化原文与合成文本排重。记录的 `anchors` 含位置、尝试号、片段 ID 和音频摘要。参考声纹与每条入选声纹分别单位化，再求均值并单位化。短句自身不加入均值。与其他角色的比较仍使用各自的原始参考声纹。

| `status` | 解释 |
|---|---|
| `consistent` | 聚合相似度及区分余量达标，且原参考区分余量达标。短句仍需试听 |
| `role_conflict` | 原参考或聚合判断中，其他角色相似度不低于目标。优先核对归属 |
| `uncertain` | 相似度或区分余量不足，需对听 |
| `insufficient_context` | 可用独立历史录音不足两条 |
| `unusable_probe` | 录音太短、能量不足、疑似削波或当前证据不可用 |
| `missing_configuration` | 缺少阈值或竞争角色 |
| `context_error` | 辅助推理失败，转人工 |

`diagnostic_only=true`。原始参考与多句分数分别保存在 `reference_similarity` 和 `pooled_similarity`，对应余量见 `reference_margin`、`pooled_margin`。正式音色状态仍为 `insufficient_audio`，正式分数保持空值。所有辅助结论均只建议人工复核。对照阈值来自长句实验，尚未在情绪合成短句上独立标定。

## SenseVoice 内容报告

在 Python 中创建一次 `from voice_quality.sensevoice import SenseVoice` 对应的 `recognizer = SenseVoice()`，向 `evaluate_segment` 或 `scan_job` 传入 `recognizer=recognizer`。CLI 在 `evaluate`、`b-scan` 后加 `--asr`。优先按 B 的 `synthesis_text` 校对，本地未传入时使用 `expected_text`。报告顶层的 `expected_text` 保留原剧本，规范化后有文本改动时转人工并在有转写时附 `script_check`。

| 字段 | 含义 |
|---|---|
| `expected_text`、`transcript` | 内容检查的目标文本和语音识别结果 |
| `normalized_expected`、`normalized_transcript` | 统一全半角、大小写、常见数字读法并忽略空白和常规标点的文本 |
| `counts` | 替换、删除、插入的字符数，分别对应疑似错读、漏读、多读 |
| `differences` | 合并相邻同类差异。位置按规范化字符串计，从 0 开始，区间不含末端。插入内容与紧邻片段重复时标 `possible_repeat` |
| `cer` | 三种编辑字符总数除以规范化目标字数。整批按总编辑数除以总字数计算。大量插入可超过 1 |

`pass` 表示规范化文字一致。出现文字差异时返回 `needs_review`。空转写为 `empty_transcript`，非空目标的 CER 为 1。未启用、缺少目标、文本超过 2048 个规范化字符、识别异常分别返回 `not_run`、`missing_text`、`text_too_long`、`asr_error`，CER 均为 `null`。

音频证据不足时为 `insufficient_audio`。启用 ASR、提供有效 `synthesis_text` 且能量活动至少 0.5 秒时，可附诊断转写与 CER，标记 `diagnostic_only=true`。否则 CER 为空。音色分数始终为空，建议人工试听，诊断结果不触发自动放行或重试。

专有名词、同音字、电话号以及多音字可能出现识别或规范化偏差。文字一致也不能证明发音、情绪完全正确。请保留试听环节，尤其是短句和带有特殊读法的句子。

## B 如何处理重试建议

`decide_retry(report, retries_completed=0, max_retries=2)` 输出以下动作之一。

- `accept` 表示音色与内容均满足配置要求。
- `retry` 给出单项 `adjustment.instruction`，B 执行后由 C 复检。
- `accept_identity_only`：身份检查通过，继续完成其他质量检查。
- `verify_voice_mapping_then_regenerate`：核对参考声音映射，并在剩余预算内生成新的候选。
- `manual_review`：阈值未标定、输入证据不足、削波可疑或重试次数耗尽，交人工确认。

B 维护重试计数、排队、候选保存和任务恢复。C 返回建议，不调用 CosyVoice。正式使用阈值前需固定模型、前处理与角色参考配置，用标定集确定阈值，在独立测试集复核。

在 B 的任务报告中，最终决定以 `results[].decision.payload` 为准。该字段已合并历史复检结果和停止条件。`decision.issue` 为诊断分类，`stop_reason` 解释为何停止重试，`comparison` 包含候选指标和推荐尝试号。自动审核报告再按 `rounds[]` 组织每次扫描。详见[自动质检与重试](自动质检与重试.md)。
