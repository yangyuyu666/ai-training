# 韵诵千言 · C 模块语音质检与选声

本目录是 C 负责的质量检测模块。CAM++ 判断配音与哪位角色的参考音色最接近，SenseVoice 将配音转写后与实际合成文本逐字比对，同时保留原剧本。两个模型都在本机 CPU 上运行，报告可交给 B、D 使用。

**下一轮联调**　[ABCD 真实配音闭环联调清单](ABCD真实配音闭环联调清单.md) 包含依赖、交付物、命令与验收表。A、B、C 可以先通过接口完成真实重录及复检，D 并行接入页面。

## 快速查看工作台

在 `member3` 目录使用 Python 3.12 和 PowerShell。只看四角色演练报告时无需模型、GPU 或 B 服务。

```powershell
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements-dev.txt
& $py scripts/serve_demo.py
```

打开 [本地工作台](http://127.0.0.1:8002/workbench) 检查四个片段的检测结果、重试历史和人工复核原因。仓库中的回放报告不含音频，缺少 WAV 缓存时不能播放。按 Ctrl+C 停止服务。执行 `& $py -m pytest tests -q` 运行测试，未准备资源时对应的模型和音色库测试会跳过。

| 使用目标 | 入口 |
|---|---|
| 对接真实合成和审核 | [给 B 的说明](C模块联调说明_发B.md) · [重试策略](自动质检与重试.md) |
| 前端读取报告 | [给 D 的说明](C模块质检接口_发D.md) · [API 样例](reports/api_examples/) |
| 准备模型和评测 | [安装](#在另一台机器安装) · [接口定义](INTERFACE.md) |

本目录提供源码、测试、资源清单、回放样例和实验结果。权重、原始音频、声纹缓存、SQLite 库、组内任务和带音频的 HTML 仅保存在本地。`reports/live/` 下的文件需按文档生成。

## C11 智能选声

[选声方法和导入说明](C11智能选声.md) · [选声页面预览](reports/casting/选声预览.png)

根据角色的朗读指令、情绪和可编辑的声线偏好匹配候选，结合 CAM++ 声纹差异为同一任务的多个角色分配不同音色。可试听、锁定或导出选声方案。

## C10 质检工作台

[演示与使用说明](C10质检工作台.md) · [工作台前端源码](voice_quality/workbench/)

工作台支持项目切换、候选对听与去重、逐字差异、角色音色矩阵、审核历史、跨章趋势、本地复核笔记和 CSV 导出。服务模式复用已有 `serve-reports` 命令，打开 `/workbench` 即可。离线演示版整合四个本地报告库，无需启动服务。

## C9 跨章节音色漂移

[实验报告](reports/chapter_drift/实验报告.md) · [六章对听、建档和查询](跨章节音色漂移.md)

用本地声纹档案比较同一角色在不同章节中的声音。按书中顺序取每章的最新已建档版本，分别提示单句异常、串角和连续章节偏移。换声后重新建档。C9 只给出复核线索，未接管 B 的审核。

## C8 短句辅助复核

[实验报告](reports/short_context/实验报告.md) · [逐条分数](reports/short_context/trials.csv)

当同一任务内已有至少两条独立、合格的同角色长句时，用它们和参考音建立辅助声纹。保留原参考音的角色冲突检查。短句仍交人工复核，辅助判断帮助决定先听哪些片段。在线扫描、自动审核和离线联调均可使用，详见 [接口说明](INTERFACE.md#短句辅助复核)。

已准备 C2 录音与模型后，在 member3 目录复现实验。试听页包含本地音频，仅供组内使用。

```powershell
& '.\.venv\Scripts\python.exe' scripts/run_short_context.py
```

测试集中 36 条已知角色裁剪短句的正确角色支持数从 33 增至 35。两条自然短句均来自同一人，两种方案各支持一条。仍需更多自然短句和真实情绪合成录音，以检验实际场景表现。

## 《迟到》离线联调

在已准备好 CAM++、SenseVoice 和实验阈值文件的 member3 目录运行以下命令。脚本默认从仓库上一级目录读取 `A模块联调包_发BCD.zip` 和 `B模块质检联调包_发C_2619228.zip`，也可用 `--a`、`--b` 指定这两份包的路径。

```powershell
& '.\.venv\Scripts\python.exe' scripts/review_bundle.py
```

脚本校验两版剧本、角色绑定、参考音和转写摘要、候选哈希、WAV 格式与缓存复用。报告保留所有尝试号，按音频哈希去重统计。仅将已完成快照作为本地只读档案，不提交审核。再次运行会更新以下本机结果。

- 本地生成 `reports/live/chidao/README.md` 和 `reports/live/chidao/试听对比.html`，仅供组内使用。试听页内嵌参考音和候选 WAV。
- 仓库上一级的 `C模块_迟到两版质检回传_发AB.zip` 只包含两份任务 JSON、汇总、CSV、动作示例和说明。
- D 可按 [查询说明](C模块质检接口_发D.md) 用独立的 `.quality/chidao.sqlite3` 查询 2 个任务和 9 条记录。历史模拟审核不导入。

本次 6 段独立录音中，旁白两段、李四一段达到实验阈值。张三三版不足 2 秒，全部转人工试听。第一版 0.9 倍速重录来自 B 的历史包。尚需另建在线任务验证实际审核和定向重试。

如需演示 B 接收决定、重试、复检和导出，请看 [《迟到》本地队列演练](自动质检与重试.md#迟到本地队列演练)。其独立测试版本包含一次人为注入的重复朗读，不计入上述样本。

与 B 联调请看 [C 模块联调说明](C模块联调说明_发B.md)，包含四角色实测矩阵、报告样例、只读扫描与人工回写命令。

[自动质检与重试](自动质检与重试.md) 介绍四种受控演练、定向重试条件、候选比较以及 `b-auto` 命令。默认只预览，自动执行时由 B 重新合成。

## C2 音色阈值实验

[实验报告与复现命令](reports/calibration/实验报告.md) · [交互演示生成脚本](scripts/export_calibration_demo.py) · [200 条录音的固定清单](data/aishell3_calibration.json)

初步标定使用 AISHELL-3。录音缓存在 `data/raw/aishell3`，不随 Git 提交。配置 `reports/calibration/thresholds.json` 只供显式预览，适用于 `evaluate`、`b-scan`、`b-auto` 的 `--threshold-file` 参数。CLI 会核对模型和前处理版本，不能与 `--submit` 或手动数字阈值共用。未指定时仍使用原来的未标定策略。真实情绪合成的阈值需要独立验证。

## 质检记录与 D 的查询接口

接口与展示规则见 [给 D 的联调说明](C模块质检接口_发D.md)。本机可以直接打开 `reports/quality_review.html` 试听。其他机器首次生成演练数据时，先按下面的安装步骤准备依赖和权重，然后在 `member3` 运行以下命令。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py scripts/run_b_replay.py --member2 ../member2 --auto --db .quality/demo.sqlite3
& $py scripts/export_quality_demo.py
& $py scripts/serve_demo.py
```

演练从仓库相邻的 `member2` 读取代码和样音，模拟推理只在测试进程内运行。只运行演示包时按联调说明启动即可。

正式任务使用另一份库。完成 `b-scan`、`b-auto` 或已提交的 `b-review` 后，CLI 会归档结果到 `.quality/reports.sqlite3`，也可以显式传入 `--db`。自动审核过程中仍使用原 JSON 检查点，循环退出时入库。程序中断后可用下面的导入命令恢复已有记录。只读服务不主动连接 B。启动前先停止使用同一端口的演示服务。

```powershell
# 导入已有扫描或审核记录可选。单独的人工回执应在对应扫描后导入。
& $py -m voice_quality report-import reports/live/实际报告.json
& $py -m voice_quality serve-reports --port 8002 --origin http://localhost:5173
```

数据库按任务、片段位置和尝试号保存各候选，每个候选保留当前有效评估。完整报告重复导入会跳过，同一候选的音频哈希变化或跨任务混入会回滚本次文件。CLI 仍保留原始 JSON，便于审计不同时间的复检。数据库、演练 WAV 缓存、含音频的本地 HTML 和正式报告默认不进入 Git。服务默认只监听本机，没有登录鉴权，请勿向公网开放。

## 当前可运行的功能

| 功能 | 状态 |
|---|---|
| 录音读取、16 kHz 重采样、声道选择、时长/能量/削波检查 | 已运行验证 |
| 官方 CAM++ 权重加载与 192 维特征提取 | 已运行验证，CPU |
| 同人/异人余弦相似度比较 | 已用官方有标签样本实测 |
| 角色参考特征缓存，按音频内容、模型及前处理版本失效 | 已实现并测试 |
| 多角色参考档案、目标相似度、角色间区分余量 | 已实现，支持每角色多条参考 |
| 定向重试、历史候选比较和自动复检 | 已在 B 隔离队列验证，待真实重录验收 |
| SQLite 质检记录与只读查询 API | 支持审核历史、分页筛选、重试对比及演练试听 |
| B 接口读取、版本和哈希检查、人工回写 | 已用 B 的实际服务代码和 MP3 回放验证，待在线合成联调 |
| 目标分数和角色区分余量标定 | 普通话中性录音初测完成，待项目多情绪原始候选复核 |
| SenseVoice 回转写、中文字符错误率与差异定位 | 可通过 `content`、`evaluate --asr`、`b-scan --asr` 使用 |

## 直接运行本机已经准备好的演示

在 PowerShell 执行：

```powershell
# 在 member3 目录执行，首次使用先完成下方的安装和资源准备
& '.\.venv\Scripts\python.exe' scripts/run_demo.py
```

输出会写入 `reports/demo_summary.json`、`reports/quality_report.json` 和 [实测结果](reports/实测结果.md)。模型和三条示例录音已经下载到本地，演示运行可以离线完成。

本次真实输出如下，完整数值由脚本重新计算：

| 比较样本 | 实测余弦相似度 |
|---|---:|
| 官方 speaker1 的两段不同台词 | 0.693604 |
| 官方 speaker1 与 speaker2 | -0.084176 |

这些是三条官方例子的推理检查，样本数量不足以估计准确率或标定阈值。相似度允许出现负数。

## 在另一台机器安装

建议使用 Python 3.12。在 `member3` 中执行：

```powershell
python -m venv .venv
& '.\.venv\Scripts\python.exe' -m pip install -r requirements-dev.txt
& '.\.venv\Scripts\python.exe' scripts/prepare_assets.py
& '.\.venv\Scripts\python.exe' scripts/prepare_sensevoice.py
& '.\.venv\Scripts\python.exe' scripts/run_demo.py
& '.\.venv\Scripts\python.exe' -m pytest tests -q
```

首次安装与下载需要网络。本机环境采用 `--system-site-packages` 复用已有 CPU 版 PyTorch。通过 `scripts/prepare_sensevoice.py` 获取约 239 MB 的 INT8 模型和词表并验证 SHA-256。只做音色检查时可以跳过这一步。

CAM++ 权重约 28 MB。下载脚本获取官方权重、三条有标签示例和 CAM++ 网络代码，记录来源版本与 SHA-256。后续运行优先复用本地资源。模型、音频、环境与特征缓存由本目录 `.gitignore` 排除。

## 检查自己的音频

```powershell
# 仅检查音频，不加载神经网络
& '.\.venv\Scripts\python.exe' -m voice_quality inspect '你的录音.wav'

# 提取特征并比较两段声音，可选保存报告
& '.\.venv\Scripts\python.exe' -m voice_quality compare '参考.wav' '待检测.wav' --output reports/pair.json

# 运行多角色报告，示例中相对路径以 JSON 文件位置为准
& '.\.venv\Scripts\python.exe' -m voice_quality evaluate examples/request.json --output reports/quality_report.json
```

目前默认使用 CPU，适合短片段验证。有 CUDA 环境可显式使用 `--device cuda`。CPU 推理线程默认 2，可用 `--threads` 调整。

## 台词校对

在 `member3` 目录用 PowerShell 执行。校对自己的单句录音时替换文件名和原文。多角色检查需要在输入 JSON 中提供 `expected_text`。

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m voice_quality content '片段.wav' --text '你明明答应过我，为什么还要骗我！' --output reports/live/line.json
& $python -m voice_quality evaluate '你的请求.json' --asr --output reports/live/quality.json
```

使用 B 的四角色回放样例时，完整仓库使用 `../member2`。

```powershell
& $python scripts/run_b_replay.py --member2 ../member2
& $python scripts/run_content_demo.py --member2 ../member2
```

第一个命令生成[四角色质检报告](reports/b_replay_summary.json)。第二个命令生成[受控测试结果](reports/content_demo.json)和本地试听页 `reports/content_listening.html`。试听页内嵌四段 WAV，直接用浏览器打开即可，默认不纳入 Git。受控测试分别改变预期文本、移除音频末尾和重复整句，用于展示核对流程。

## 核心判定规则

1. 录音统一转为 16 kHz。多声道选择能量最高的声道，减少反相混合导致的抵消。
2. 时长低于 2 秒或粗略能量活动不足 1 秒时，返回 `insufficient_audio`。这两项是本模块可调整的保守输入策略。能量检查不能证明音频包含有效单人语音。
3. 单段超过 60 秒时要求显式切分，避免隐式截断和过大的推理开销。
4. CAM++ 使用 80 维、25 ms 窗长、10 ms 帧移、零抖动、均值归一化的 Kaldi 兼容 FBank。为适配本机依赖，使用 kaldi-native-fbank 实现前端。
5. 每条参考特征归一化，多条参考取均值后再次归一化，形成角色基准。
6. 比较目标相似度以及 `margin = 目标分数 - 最高其他角色分数`。只有一个角色参考时，`margin` 为 `null`，`role_confusion_checked` 为 `false`。
7. 默认没有通过阈值，返回 `uncalibrated` 并建议人工复核。CLI 可同时传入 `--self-min`、`--margin-min` 验证决策分支，报告会注明阈值由调用者提供，尚未由工具验证。
8. 发现疑似削波时转人工复核。判断目标声音偏离后给出核对声音配置和重生成建议，B 负责执行，默认最多两次重试。

音色检测的“通过”只覆盖角色声音，内容复核状态仍单独保留。台词原本应该由谁说，需要 A 的剧本分析与人工校对。

## 代码入口

```text
member3/
  voice_quality/
    audio.py           音频读取和输入检查
    embedder.py        CAM++ 加载、FBank、特征缓存
    scoring.py         相似度、区分余量和重试建议
    calibration.py     配对、标定、留出测试和 ROC 指标
    policy.py          质检异常分类、单项纠正和候选比较
    automation.py      自动审核、复检、提交记录和停止条件
    report_store.py    SQLite 候选、片段状态、审核回执和导入记录
    report_api.py      FastAPI 只读查询与对比
    evaluator.py       evaluate_segment() 对接入口
    sensevoice.py      离线中文转写，校验模型和词表
    content.py         文本规范化、编辑距离和差异定位
    b_review.py        B 候选下载、校验、质检与人工决定
    cli.py             命令行工具
    vendor/            附带来源与许可证的 CAM++ 架构
  scripts/
    prepare_assets.py  下载官方资源
    prepare_sensevoice.py  下载并校验离线转写模型
    run_content_demo.py    生成受控差异样本和试听页
    run_demo.py        生成真实演示报告
    run_b_replay.py    回放 B 样音并验证审核流程
    export_quality_demo.py  从查询接口生成离线试听页和 JSON 样例
    serve_demo.py      启动演练数据库的本地只读服务
  examples/request.json
  tests/
  data/download_manifest.json
  reports/
```

接口字段及状态说明见 [接口说明](INTERFACE.md)。

## 实际验证

运行 [测试套件](tests/) 检查模型加载、特征缓存、异常音频、区分余量、接口冲突、重试上限、中文数字、插入删除替换、重复定位以及合成文本与原剧本不一致时的处理。

`reports/` 中的分数来自官方示例或 B 的合成样音，均使用 CAM++ 预训练权重。测试目录中的固定向量仅用于验证规则和接口。

## 来源

- [3D-Speaker 官方推理实现](https://github.com/modelscope/3D-Speaker/blob/main/speakerlab/bin/infer_sv.py)，架构代码固定在 `voice_quality/vendor/SOURCE.json` 中记录的提交，保留 Apache-2.0 许可证。唯一源码调整是 `DTDNN.py` 改为相对导入。
- [CAM++ 官方模型与有标签示例](https://modelscope.cn/models/iic/speech_campplus_sv_zh-cn_16k-common)，版本 `v1.0.0`。具体文件 URL 与 SHA-256 见 `data/download_manifest.json`。
- [kaldi-native-fbank](https://github.com/csukuangfj/kaldi-native-fbank)，用于 Kaldi 兼容特征提取。
- [sherpa-onnx SenseVoice 文档](https://k2-fsa.github.io/sherpa/onnx/sense-voice/index.html)和[固定版本模型仓库](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/tree/2365baeacb507f821a0c8120fcee3d484dba7a07)。下载脚本只获取权重与词表，离线识别使用中文模式。

## 下一步

使用 B 的原始候选 WAV 和多句不同情绪对白划分标定集与测试集。分别统计音色混淆、漏读、识别误报和重试改善情况，保留人工试听结论。
