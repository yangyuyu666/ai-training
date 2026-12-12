# 成员 B · 语音合成与任务执行

B 模块使用本地 Fun-CosyVoice3-0.5B，负责角色声音档案、逐句配音、生成队列、质检后的重试及 WAV/MP3 导出。

**D 首次整合请先看 [Windows 部署指南](DEPLOY.md)。** 仓库已带 5 份参考录音。D 需要在整合电脑上另装 CosyVoice 源码、模型权重和 Python 环境。部署后，D 的后端通过 `http://127.0.0.1:8001` 调用同机的 B 服务，B 同学的电脑可以关机。

## 目录结构

```text
member2/
├── README.md
├── DEPLOY.md                          # D 从零安装、下载模型、启动和验收
├── 联调说明.md                         # A 的剧本输入、C 的候选读取与质检回写
├── demo/
│   ├── four-voice-baseline.mp3          # 四个音色朗读同一句台词的成品
│   ├── baseline-results.json           # 基线任务结果和耗时
│   └── review-results.json             # 缓存复用与重生成的验收记录
└── voice_backend/
    ├── README.md                       # 环境准备、服务启动、接口和测试
    ├── service.py                      # FastAPI 接口、队列、质检回写和导出
    ├── synthesis.py                    # CosyVoice 适配、音色注册和逐句合成
    ├── test_service.py                 # 任务生命周期和断点恢复测试
    ├── profiles.example.json           # 演示音色配置和参考录音转写
    ├── segments.example.json           # 待合成的剧本片段示例
    ├── references/                     # 4 份 AISHELL-3 角色参考 WAV 和 1 份旁白参考 WAV
    ├── requirements.win-cu121.lock.txt  # Windows CUDA 12.1 依赖锁
    ├── cosyvoice-low-memory.patch       # 本地 CosyVoice 的低内存补丁
    └── model.sha256                    # 模型文件校验摘要
```

## 联调与试听

- [部署、测试与性能记录](voice_backend/README.md)
- [与 A、C 的接口及联调说明](联调说明.md)
- [四音色基线试听](demo/four-voice-baseline.mp3)
- [基线数据](demo/baseline-results.json)与[重生成验证数据](demo/review-results.json)

部署命令从 `member2/` 执行。`CosyVoice/`、模型权重和 `.cosyvoice-env/` 按部署文档在本地准备。启动服务后，运行数据默认写入本地 `voice-data/`，其中 `audio/` 存放逐句候选，`exports/` 存放导出成品。C 通过任务接口返回的候选 URL 读取新音频。
