# 语音合成服务 Windows 部署指南

语音合成在本地运行。仓库提供服务代码、依赖清单、补丁、参考 WAV 和转写。CosyVoice 源码、权重及 Conda 环境需在本地准备，无需百炼 API Key。只想先听效果可直接播放[四音色样例](demo/four-voice-baseline.mp3)。

## 1. 首次准备

以下按 Windows 64 位、NVIDIA 显卡和 PowerShell 编写。测试机是 RTX 3050 Ti Laptop。建议先预留 30 GB 给环境、下载缓存和权重，章节音频另算。本机纯 CPU 推理在声学模型计算时发生访问冲突，未通过验收。下面的复现步骤使用 CUDA。

安装 [Git](https://git-scm.com/downloads/win)、[Miniconda](https://www.anaconda.com/download/success) 和 [FFmpeg](https://ffmpeg.org/download.html)。将 FFmpeg 的 `bin` 目录加入 PATH。打开能运行 `conda` 的 PowerShell，在团队仓库根目录执行以下命令。之后所有命令都在 `member2` 执行。每步成功再继续。

```powershell
Set-Location .\member2
git --version
conda --version
ffmpeg -version
nvidia-smi
```

若 `nvidia-smi` 失败，先检查 NVIDIA 驱动。使用短路径如 `D:\ai-training` 可减少 Windows 路径过长的问题。

## 2. 安装源码和独立环境

只在首次安装时克隆 [CosyVoice 官方源码](https://github.com/QwenAudio/CosyVoice)。先切换到 B 实测的提交，再拉取该版本对应的 Matcha-TTS 并应用补丁。

```powershell
git clone https://github.com/QwenAudio/CosyVoice.git CosyVoice
git -C CosyVoice checkout 074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc
git -C CosyVoice submodule update --init --recursive
git -C CosyVoice submodule status
git -C CosyVoice apply ../voice_backend/cosyvoice-low-memory.patch
```

Matcha-TTS 提交应为 `dd9105b34bf2be2230f4aa1e4769fb586a3c824e`。新版补丁在低内存模式下逐个从 CPU 加载权重，CUDA 上的语言模型和声学模型使用半精度，声码器保留原精度。

若已装过旧版补丁，且只有 `cosyvoice.py` 和 `frontend.py` 打过补丁，只补上第三个文件。全新安装跳过这条命令。

```powershell
git -C CosyVoice apply --include=cosyvoice/cli/model.py ../voice_backend/cosyvoice-low-memory.patch
```

可用 `git -C CosyVoice apply --reverse --check ../voice_backend/cosyvoice-low-memory.patch` 只读检查三个文件是否都已打补丁。成功时无输出。

```powershell
$env:PYTHONUTF8 = '1'
conda create --prefix .\.cosyvoice-env python=3.10 pip -y
$py = (Resolve-Path .\.cosyvoice-env\python.exe).Path
& $py -m pip install --upgrade 'pip>=25.3'
'setuptools<81' | Set-Content -Encoding ascii .\.cosyvoice-env\build-constraints.txt
& $py -m pip install --build-constraint .\.cosyvoice-env\build-constraints.txt -r .\voice_backend\requirements.win-cu121.lock.txt
& $py -m pip check
& $py -c "import torch, torchaudio; print(torch.__version__, torchaudio.__version__, torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
```

锁文件包含 PyTorch 和 torchaudio 2.3.1 的 cu121 版，构建约束用于旧版 Whisper。预期输出包含 `True` 和显卡名。若显示 `False`，检查驱动、解释器路径和 torch 版本。无需再用上游 requirements 覆盖本环境。

## 3. 下载并校验模型

下载 [ModelScope 上的 FunAudioLLM/Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512)，也可从 [Hugging Face 同名模型](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512/tree/main) 手动取文件。下面只下载推理所需文件，约 5.4 GB。下载源名称带 `-2512`，B 默认读取的本地目录名不带这个后缀。

```powershell
$env:MODELSCOPE_CACHE = Join-Path $PWD '.modelscope-cache'
$py = (Resolve-Path .\.cosyvoice-env\python.exe).Path
$model = Join-Path $PWD 'CosyVoice\pretrained_models\Fun-CosyVoice3-0.5B'
& $py -c "import sys; from modelscope import snapshot_download; snapshot_download('FunAudioLLM/Fun-CosyVoice3-0.5B-2512', local_dir=sys.argv[1], allow_patterns=['campplus.onnx','cosyvoice3.yaml','flow.pt','hift.pt','llm.pt','speech_tokenizer_v3.onnx','CosyVoice-BlankEN/*'])" $model
```

也可以直接从已部署的机器复制整个 `Fun-CosyVoice3-0.5B` 文件夹，跳过下载。确保 `$model\cosyvoice3.yaml` 和 `$model\CosyVoice-BlankEN\config.json` 都存在，中间不要多套一层目录。若放在其他盘，校验前将 `$model` 改成实际绝对路径，并在每次启动服务前设置 `$env:VOICE_BACKEND_MODEL = 'E:\models\Fun-CosyVoice3-0.5B'`（替换为实际路径）。

用[清单](voice_backend/model.sha256)核对 11 个原始文件。若缺少或不匹配，重新取得对应文件再继续。

```powershell
Get-Content .\voice_backend\model.sha256 | ForEach-Object {
    $hash,$name = $_ -split '\s+',2
    if ((Get-FileHash -LiteralPath (Join-Path $model $name) -Algorithm SHA256 -ErrorAction Stop).Hash -ne $hash) {
        throw "Mismatch $name"
    }
    "OK $name"
}
```

小内存电脑如需复现 B 的分离式 tokenizer，可按[低内存说明](voice_backend/README.md#本机运行)生成两个额外文件，约占 1 GB。未生成时补丁会读取原始 ONNX。

## 4. 每次开机后启动

在 `member2` 打开 PowerShell，执行下列命令并保持窗口运行。只启动一个 Uvicorn Worker。按 Ctrl+C 停止。

```powershell
$env:PYTHONUTF8 = '1'
$env:HF_HOME = Join-Path $PWD '.hf-cache'
$env:MODELSCOPE_CACHE = Join-Path $PWD '.modelscope-cache'
$env:COSYVOICE_LOW_MEMORY = '1'
& .\.cosyvoice-env\python.exe -m uvicorn voice_backend.service:app --host 127.0.0.1 --port 8001
```

在浏览器打开 [健康检查](http://127.0.0.1:8001/health)，应看到 `database` 为 `ready`，`worker`、`model_files`、`ffmpeg` 均为 `true`。根路径 `/` 返回 404 属正常现象。[接口页面](http://127.0.0.1:8001/docs)可以查看参数。模型在首次合成时加载，健康检查通过后还要试生成。

### 模型按需加载

API 进程维护队列和数据库。遇到需要生成的片段时，队列才启动一个独立的 CosyVoice 进程。连续的合成和重录可复用它。最后一次推理结束后，默认空闲 300 秒退出推理进程，API 继续在线。等待质检、查看任务、下载候选、试听参考音、导出和缓存命中都不会加载模型或延长倒计时。下次真正合成时需重新等待模型加载。

`GET /health` 的 `inference_pid` 为空表示没有推理进程，有数字表示进程已启动，可能仍在加载模型。`idle_seconds` 表示空闲超时秒数。需要调整时可在启动前设置 `$env:VOICE_BACKEND_IDLE_SECONDS = '300'`，仅接受正整数。推理进程异常退出时，当前任务会标为失败，检查错误后可用 `POST /jobs/{job_id}/resume` 恢复。重启 API 时继续使用原来的数据目录、模型路径及音色档案，无需重新提交待审任务。

## 5. 独立生成一句并试听

另开 PowerShell，在 `member2` 执行。以下请求绑定一个角色，跳过 C 的质检，便于先验证 B。首次加载可能需要几分钟。

```powershell
$base = 'http://127.0.0.1:8001'
Invoke-RestMethod "$base/voices"
Invoke-RestMethod "$base/projects/voice-check/bindings/hero" -Method Put -ContentType 'application/json' -Body '{"voice_id":"aishell_ssb1020"}'
$body = '{"project_id":"voice-check","script_version":1,"require_review":false,"segments":[{"segment_id":"line1","character_id":"hero","text":"大家好，欢迎收听今天的故事。"}]}'
$job = Invoke-RestMethod "$base/jobs" -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
$url = "$base/jobs/$($job.job_id)"
do {
    Start-Sleep -Seconds 5
    $result = Invoke-RestMethod $url
    $result.state
} while ($result.state -in 'queued','running')
if ($result.state -eq 'completed') {
    Invoke-WebRequest "$url/export/wav" -UseBasicParsing -OutFile ".\voice-data\voice-check.wav"
} else {
    $result | ConvertTo-Json -Depth 8
}
```

播放 `member2\voice-data\voice-check.wav`，确认台词清晰且完整。若状态为 `failed`，先读 `error` 和服务窗口日志。显存不足时关闭其他占显存的程序，确认补丁和低内存变量生效。重复提交相同请求会复用任务，想再次测试推理可修改台词并增加 `script_version`。

## 6. 接入整个平台

已绑定角色并启动 A 后，可在 B 的接口页调用 `POST /chapters/{chapter_id}/jobs?expected_version=1`，把版本号替换成实际值。B 默认从 `http://127.0.0.1:8000` 读取剧本。若 A 在其他地址，启动 B 之前设置 `$env:VOICE_BACKEND_A_URL`。详见[章节版本与审核规则](联调说明.md#在线章节任务)。

- 应用后端与语音合成服务 在同一台 Windows 主机上运行时，把语音合成服务的请求基地址配置为 `http://127.0.0.1:8001`。浏览器前端若在其他端口，建议经应用后端或开发代理转发请求和音频，避免跨域。其他电脑或容器里的 `127.0.0.1` 指向其自身。
- 按[接口说明](voice_backend/README.md#接口联调)先绑定 A 的角色 ID，再提交剧本。正式联调保留默认 `require_review=true`，由 C 读取候选并回写判定。`awaiting_review` 表示正在等质检。客户端轮询到 `completed` 后再导出 WAV 或 MP3。
- 默认参考音色见 [profiles.example.json](voice_backend/profiles.example.json)。任务库、候选和导出保存在 `member2/voice-data/`。如需换目录，启动前设置 `VOICE_BACKEND_DATA`。这些运行数据、模型和环境均不提交到 Git。
