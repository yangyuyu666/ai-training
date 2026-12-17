# 成员 B · 语音合成与任务执行

B 模块使用本地 Fun-CosyVoice3-0.5B，负责角色声音档案、逐句配音、生成队列、质检后的重试及 WAV/MP3 导出。

**[Windows 部署指南](DEPLOY.md)** 介绍如何安装 CosyVoice、下载模型权重、配置 Python 环境并生成第一条语音。仓库已包含 20 份参考录音（1 份旁白 + 9 份 AISHELL-3 兼容参考 + 10 组全中文音色池 `v01`–`v10`）。服务启动后，同机应用可通过 `http://127.0.0.1:8001` 调用。

## 目录结构

```text
member2/
├── README.md
├── DEPLOY.md                          # 环境安装、下载模型、启动和验收
├── 联调说明.md                         # A 的剧本输入、C 的候选读取与质检回写
├── demo/
│   ├── four-voice-input.json           # 普通朗读基线输入
│   ├── four-voice-fp16.json / .mp3     # 半精度补丁下的逐句指标和试听
│   ├── scene-v1.mp3 / scene-v2.mp3     # 《迟到》两版成品（旧 AISHELL-3 基线）
│   ├── scene-v1.json / scene-v2.json   # 对应候选、审核回写与合成指标
│   ├── scene-pool-v1.mp3 / scene-pool-v2.mp3   # 《迟到》新音色池成品（narrator + v02 + v07）
│   ├── scene-pool-v1.json / scene-pool-v2.json # 新音色池版的候选、审核回写与合成指标
│   ├── mirror-pool-v1.mp3 / mirror-pool-v2.mp3   # 《镜子里的观众》新音色池成品（v08 + v05 + v06）
│   ├── mirror-pool-v1.json / mirror-pool-v2.json # 《镜子里的观众》两版候选、缓存命中与合成指标
│   ├── four-voice-baseline.mp3          # 四个音色朗读同一句台词的成品
│   ├── baseline-results.json           # 基线任务结果和耗时
│   └── review-results.json             # 缓存复用与重生成的验收记录
└── voice_backend/
    ├── README.md                       # 环境准备、服务启动、接口和测试
    ├── service.py                      # FastAPI 接口、队列、质检回写和导出
    ├── inference.py                    # 按需启动推理进程，空闲 5 分钟后退出
    ├── synthesis.py                    # CosyVoice 适配、音色注册和逐句合成
    ├── test_service.py                 # 任务生命周期和断点恢复测试
    ├── check_scene.py                  # 用 A 的两版样例跑真实合成，模拟质检
    ├── profiles.example.json           # 演示音色配置和参考录音转写
    ├── segments.example.json           # 待合成的剧本片段示例
    ├── references/                     # 1 份旁白、9 份 AISHELL-3 参考 WAV 及 pool/ 下 10 组中文音色池
    ├── requirements.win-cu121.lock.txt  # Windows CUDA 12.1 依赖锁
    ├── cosyvoice-low-memory.patch       # 本地 CosyVoice 的低内存补丁
    └── model.sha256                    # 模型文件校验摘要
```

## 联调与试听

《迟到》含旁白、张三和李四。可直接试听**新中文音色池成品**（旁白 `narrator` + 张三 `v02` + 李四 `v07`）：[新音色第一版](demo/scene-pool-v1.mp3) / [新音色第二版](demo/scene-pool-v2.mp3)，并与旧 AISHELL-3 基线（[旧第一版](demo/scene-v1.mp3) / [旧第二版](demo/scene-v2.mp3)）对比第二句“你怎么才来”的表现力。两套成品都由本地 CosyVoice 合成，审核回写为模拟数据。复现命令和逐句耗时见[实测记录](voice_backend/README.md#迟到联调)。

《镜子里的观众》共 11 段，使用新中文音色池（旁白 `v08` + 林夏 `v05` + 周远 `v06`）合成了两版完整成品：[第一版](demo/mirror-pool-v1.mp3) / [第二版](demo/mirror-pool-v2.mp3)（v2 命中 10/11 次缓存，仅重算变更的位置 4），对应指标见 [v1 数据](demo/mirror-pool-v1.json) 与 [v2 数据](demo/mirror-pool-v2.json)。

- [部署、测试与性能记录](voice_backend/README.md)
- [与 A、C 的接口及联调说明](联调说明.md)
- [四音色半精度试听](demo/four-voice-fp16.mp3)与[早期基线试听](demo/four-voice-baseline.mp3)
- [基线数据](demo/baseline-results.json)与[重生成验证数据](demo/review-results.json)

部署命令从 `member2/` 执行。`CosyVoice/`、模型权重和 `.cosyvoice-env/` 按部署文档在本地准备。启动服务后，运行数据默认写入本地 `voice-data/`，其中 `audio/` 存放逐句候选，`exports/` 存放导出成品。C 通过任务接口返回的候选 URL 读取新音频。
