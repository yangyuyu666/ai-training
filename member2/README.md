# 成员 B · 语音合成与任务执行

B 模块使用本地 Fun-CosyVoice3-0.5B，负责角色声音档案、逐句配音、生成队列、质检后的重试及 WAV/MP3 导出。

- [部署、测试与性能记录](voice_backend/README.md)
- [与 A、C 的接口及联调说明](联调说明.md)
- [四音色基线试听](demo/four-voice-baseline.mp3)
- [基线数据](demo/baseline-results.json)与[重生成验证数据](demo/review-results.json)

部署文档中的命令从本目录执行。请在本目录准备 `CosyVoice/`、模型权重和 `.cosyvoice-env/`。模型版本、权重摘要和 Windows 依赖锁均随代码提供。发布到本仓库的是 B 的源码、联调素材和精选的验收产物。
