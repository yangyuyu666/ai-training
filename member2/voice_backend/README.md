# B 模块：角色配音与任务执行

## 本机运行

首次安装请先按 [Windows 部署指南](../DEPLOY.md) 下载源码和权重、配置依赖并验收。下文的工作目录均为团队仓库的 `member2/`。需要 Python 3.10、CUDA 版 torch 和 torchaudio 2.3.1、CosyVoice 及 Matcha-TTS 子模块、Fun-CosyVoice3-0.5B 权重，以及 PATH 中的 FFmpeg。

复现版本为 CosyVoice `074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc`、Matcha-TTS `dd9105b34bf2be2230f4aa1e4769fb586a3c824e`、[Fun-CosyVoice3-0.5B-2512 权重](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512)。原始权重文件摘要见 `model.sha256`，Windows CUDA 12.1 依赖见 `requirements.win-cu121.lock.txt`。重装旧版 Whisper 时，将构建依赖约束为 `setuptools<81`（pip 的 `--build-constraint`），运行环境也保留锁定的 setuptools 版本。

```powershell
$env:PYTHONUTF8 = '1'
$env:HF_HOME = Join-Path $PWD '.hf-cache'
$env:MODELSCOPE_CACHE = Join-Path $PWD '.modelscope-cache'
$env:COSYVOICE_LOW_MEMORY = '1'
& .\.cosyvoice-env\python.exe -m uvicorn voice_backend.service:app --host 127.0.0.1 --port 8001
```

浏览 `http://127.0.0.1:8001/docs` 查看请求结构和调用接口。保持单服务进程和单 Worker；SQLite 数据、候选音频和导出文件默认保存到 `voice-data`，可通过 `VOICE_BACKEND_DATA` 指定其他目录。

模型目录可通过 `VOICE_BACKEND_MODEL` 设置。默认使用本地权重并在首个任务时加载。低内存模式使用本机 CosyVoice 副本中的可选改动，先打开 CPU 音频 tokenizer，再加载 PyTorch 模型。该模式可读取分离权重的 tokenizer 格式。WeText 下载失败时 CosyVoice 会降级，含数字、日期等的文本宜在剧本侧先写明读法。

重新检出未打补丁的 CosyVoice 后，从 `member2/` 用 `git -C CosyVoice apply ../voice_backend/cosyvoice-low-memory.patch` 恢复低内存改动。若需生成分离文件，使用该环境在模型目录运行下面的 Python 代码。仅在两个输出文件均不存在时执行一次，保留原始 ONNX 文件。

```python
import onnx

model = onnx.load("speech_tokenizer_v3.onnx")
onnx.save_model(
    model,
    "speech_tokenizer_v3.external.onnx",
    save_as_external_data=True,
    all_tensors_to_one_file=True,
    location="speech_tokenizer_v3.weights",
    size_threshold=1024,
    convert_attribute=True,
)
```

## 声音档案

绑定前先用 `GET /voices` 查看 `gender`，再听 `GET /voices/{voice_id}/preview` 的真人参考音和实际台词。说话人标签来自 [AISHELL-3 的 spk-info.txt](https://huggingface.co/datasets/AISHELL/AISHELL-3/blob/main/spk-info.txt)。非该数据集且未注明的档案返回 `null`。增加参考音后要重启 API 才能加载新档案。已有任务保留提交时的绑定；换音色后需重新提交剧本并使用新任务 ID。

| 标签 | voice_id |
|---|---|
| 女声（AISHELL-3 兼容） | `aishell_ssb0794`、`aishell_ssb0080`、`aishell_ssb1607`、`aishell_ssb0470`、`aishell_ssb0822`、`aishell_ssb1593` |
| 男声（AISHELL-3 兼容） | `aishell_ssb0863`、`aishell_ssb1020`、`aishell_ssb0590` |
| 旁白示例 | `narrator` |
| 全中文统一音色池（`references/pool/`） | 女声 `v01`、`v05`；男声 `v02`–`v04`、`v06`–`v10`（`GET /voices` 附带 `label` 风格描述，可自由绑定任意剧本角色） |

`profiles.example.json` 默认注册二十份档案（含上述 10 组兼容演示档案与 10 组剧本解耦全中文音色池 `v01`–`v10`），参考 WAV 均保存在 `references/`。其中九份来自 AISHELL-3 的不同普通话说话人，使用 [FastSpeech2 演示页](https://github.com/ming024/FastSpeech2/blob/master/index.html) 中标记为 Ground-Truth 的录音和对应原文，数据来源及许可见 [AISHELL-3 发布页](https://www.openslr.org/93)。旁白沿用 [CosyVoice 官方示例录音](https://github.com/QwenAudio/CosyVoice/blob/074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc/asset/zero_shot_prompt.wav)，参考音频目录附有 Apache 2.0 许可文本。

实际项目可复制该 JSON 并通过 `VOICE_BACKEND_PROFILES` 指向新文件。每条档案保存参考 WAV、逐字转写和正整数版本。改录音或转写时增加版本号并重启服务。短小的公开样本适合联调，正式挑选角色音色需要试听。

## 接口联调

1. 用 `GET /voices` 查看音色，`GET /voices/{voice_id}/preview` 获取试听。客户端用 `PUT /projects/{project_id}/bindings/{character_id}` 提交 `{"voice_id":"aishell_ssb1020"}`。绑定按项目和角色持久化，可跨章节复用。
2. A 的剧本按原顺序传给 `POST /jobs`，格式为 `{"project_id":"demo","script_version":1,"segments":[...]}`。片段字段见 `segments.example.json`。服务入口的 `character_id` 填 A 的角色 ID，CLI 示例可直接用声音档案 ID。显式 `delivery.instruction` 优先，系统可为常见情绪标签生成基本表达指令。
3. 客户端轮询 `GET /jobs/{job_id}`。C 可从同一接口取得候选音频 URL、原文、角色 ID、音色和版本以及第几次生成，在 `POST /jobs/{job_id}/segments/{position}/review/{attempt}` 回传判定。序号与首次尝试均从 0 开始。
4. C 回传 `{"action":"accept"}`、`{"action":"manual","reason":"归属可疑"}`，或 `{"action":"retry","reason":"语速过快","speed":0.9}`。每次自动重试调整一个参数，支持 `speed`、`instruction` 或 `synthesis_text`。第一次生成后最多重试两次，候选全部保留。接受时可用 `selected_attempt` 选历史候选。归属有误则由 A 修正后提交新版剧本。
5. 客户端可调用 `POST /jobs/{job_id}/cancel` 和 `POST /jobs/{job_id}/resume`。取消在当前句结束时生效；恢复保留已完成候选。相同请求返回相同任务 ID。修订剧本后重新提交，未改动的片段可复用缓存。
6. 完成后调用 `GET /jobs/{job_id}/export/wav` 或 `/export/mp3`。成品按剧本顺序拼接，句间追加 250 ms 停顿并进行整体响度处理。

缺省等待 C 的结果。可为独立生成实验显式提交 `"require_review": false`，用于制作多角色无情绪基线。B 负责执行质检决定，C 的检测算法由 C 提供。如需由 B 直接向 A 读取剧本并检查导出版本，见[在线章节任务](../联调说明.md#在线章节任务)。

## 验证与性能

```powershell
& .\.cosyvoice-env\python.exe -m unittest voice_backend.test_service -v
& .\.cosyvoice-env\python.exe voice_backend/synthesis.py voice_backend/profiles.example.json voice_backend/segments.example.json .setup-tmp/new-demo
```

第二条命令要求输出目录尚不存在。每个候选包含生成耗时、成品时长及 CUDA 峰值。任务状态另外返回缓存命中数、实时率 RTF 和重试生成耗时，RTF 为生成耗时除以生成音频时长。角色真实听感和跨章一致性使用同一测试集由团队试听或由 C 的检测模块验证。

### 迟到联调

从 `member2` 执行以下命令。使用与服务相同的环境和模型，测试时建议先停止占用显存的其他推理进程。

```powershell
$env:PYTHONUTF8 = '1'
$env:COSYVOICE_LOW_MEMORY = '1'
& .\.cosyvoice-env\python.exe -m voice_backend.check_scene
```

测试程序从[样例目录](../../member1/demo/)读取两版剧本和绑定，使用 FastAPI 测试客户端和真实合成器。它会在 `member2/voice-data/scene-随机后缀/` 创建独立的数据库、候选和两版成品。每次运行重新合成，不复用生产队列。测试会检查重复提交、候选音频、原文与角色对应、重试参数、缓存分布和两种格式的导出。

本机 RTX 3050 Ti Laptop，使用低内存补丁、单 Worker、CUDA 半精度语言模型与声学模型。三名角色均使用剧本指定的表达指令。第一版对张三执行一次模拟审核要求的 0.9 倍速重录，第二版仅修改该句的指令。审核回写仅用于验证执行流程，未测音色相似度、字错率或重音准确性。

| 剧本 | 新合成数 | 缓存命中 | 累计合成用时 | 峰值 CUDA 分配 | 成品 |
|---|---:|---:|---:|---:|---|
| [第一版记录](../demo/scene-v1.json) | 5 | 0 | 36.9 秒 | 1756.6 MiB | [9.25 秒](../demo/scene-v1.mp3) |
| [第二版记录](../demo/scene-v2.json) | 1 | 3 | 2.54 秒 | 1745.8 MiB | [9.39 秒](../demo/scene-v2.mp3) |

首次加载另耗 33.15 秒。第一版的 36.9 秒包含重录用时 6.05 秒。成品时长按 WAV 测量，MP3 编码会有少量填充。第二版缓存片段的本次耗时为零，加载耗时和显存峰值为空。候选中的 `speed` 是实际请求的倍速，`intensity` 保留 A 的原始标注。表达优先采用 `delivery.instruction`。

### 四音色普通朗读

使用与早期基线相同的四份参考录音、相同台词和顺序，关闭情绪指令。用新版补丁实测生成 14.12 秒语音，合成累计 30.99 秒，RTF 2.19，峰值 CUDA 分配 1772.6 MiB，首次加载另计 34.28 秒。试听[拼接成品](../demo/four-voice-fp16.mp3)，查看[逐句数据](../demo/four-voice-fp16.json)。硬件负载和生成长度会影响耗时，这组短句不能直接预测整章耗时。尚未做新旧精度的盲听对照。

在上方低内存环境变量生效的窗口运行以下命令。输出目录应为新目录。

```powershell
& .\.cosyvoice-env\python.exe voice_backend/synthesis.py voice_backend/profiles.example.json demo/four-voice-input.json voice-data/neutral-run
```

### 早期基线（升级半精度补丁前）

测试环境为 RTX 3050 Ti Laptop、Python 3.10.22、PyTorch 2.3.1+cu121、单 Worker、低内存模式。四个 AISHELL-3 角色读同一句台词的无情绪基线经任务接口完成，合成 14.52 秒音频用时 285.44 秒，RTF 为 19.66。PyTorch 记录的峰值 CUDA 分配为 4313.8 MiB，这个计数口径与显卡的物理显存容量不同。耗时为逐句合成累计值，另有模型首次加载和导出开销。详见[原始记录](../demo/baseline-results.json)。

普通朗读和带情绪指令的两条真实 WAV 都通过了 PCM16、24 kHz、单声道格式检查。声音相似度、情绪贴合度及跨章一致性需按统一评测集试听。断点续作、最多两次自动重试、候选保留、改文后缓存失效与两个导出格式有独立的任务接口回归测试。

另做了一轮真实重试：新版剧本复用了四个已有候选，模拟 C 返回语速调整。一次加载失败后，从失败任务恢复，只生成待重录片段。该次重录输出 3.46 秒，耗时 58.88 秒。保留原候选，接受新候选后成功导出两种格式。详见[原始记录](../demo/review-results.json)。
