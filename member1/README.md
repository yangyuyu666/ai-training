# AI 多角色有声小说平台 · A 模块

组内联调请先看[联调说明](联调说明.md)，包含两版可提交给 B 的[短剧本](demo/)、角色绑定和缓存验收步骤。下列命令在小组仓库的 `member1` 目录执行。

将小说 TXT 转成可编辑的结构化配音剧本。模型通过云端 API 接入，默认按通义千问百炼配置；本机只运行 Python 后端和 SQLite，不需要显卡。

已实现：TXT/粘贴导入、章节切分、原文位置追溯、分块 LLM 标注、角色与别名管理、跨章上下文、人工修正、版本历史、待重算片段查询、离线评估。没有实现音频生成、音质检测或前端页面，这些由 B/C/D 负责。

## 1. 本机启动

本项目使用 Python 3.12。首次运行请在 A 模块目录安装依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
```

如果没有 `.env`，复制一份配置文件：

```powershell
Copy-Item .env.example .env
```

用编辑器打开 `.env`，填入自己的配置：

```dotenv
LLM_API_KEY=
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen4-max
LLM_ENABLE_THINKING=false
```

模型名以账号控制台可用模型为准；API Key 和 BASE_URL 必须属于同一地域。也可将 BASE_URL 换成控制台提供的业务空间专属兼容地址，结尾到 `/v1`，不要重复添加 `/chat/completions`。其他 OpenAI 兼容服务可替换这三项；如果服务不支持 `response_format`，设置 `LLM_JSON_MODE=false`。修改配置后重启。

千问文字标注默认显式发送 `enable_thinking:false`。其他兼容服务若不支持该参数，可设置 `LLM_ENABLE_THINKING=` 以省略此字段。免费额度以具体模型、地域和账号控制台为准，API 接通不代表调用免费。

`qwen4-max` 默认使用 `LLM_RESPONSE_FORMAT=json_schema` 严格约束角色、标注和摘要的结构，后端继续校验原文覆盖与角色一致性。其他服务若仅支持 JSON Object，可设置 `LLM_RESPONSE_FORMAT=json_object`。

[千问 OpenAI 兼容接口说明](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)

启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

也可以双击 `start.cmd`。保持窗口打开，按 Ctrl+C 停止。

- 接口调试页面：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/health>
- OpenAPI：<http://127.0.0.1:8000/openapi.json>

未填密钥时，导入、查询和手工角色管理可用；分析接口明确返回 `LLM_NOT_CONFIGURED`，不会生成伪造的模型结果。

## 2. 第一次操作

在中文版 `/docs` 中按顺序执行以下请求。左侧选择接口，填写中文说明对应的参数，点击 **发送请求** 查看右侧返回结果。接口字段名保留开发约定，页面下方提供中文字段解释。

1. `POST /projects/import-file`：上传 `samples/短篇示例.txt`，记下返回的项目 `id` 和章节 `id`。也可用 `/projects/import` 直接粘贴文字。
2. `POST /chapters/{chapter_id}/analyze`：输入第一章 ID，正文填 `{"expected_version":0,"force":false}`。这一操作会调用真实模型并计费。
3. `GET /chapters/{chapter_id}/script`：查看旁白、对白、角色、情绪和复核标记。
4. `GET /projects/{project_id}/characters`：查看稳定角色 ID、姓名和别名。
5. 分析第二章，观察已有角色、别名和前章摘要是否被正确利用。
6. `PATCH /segments/{segment_id}`：正文例如 `{"expected_script_version":1,"emotion":"angry","instruction":"愤怒地质问"}`。
7. `GET /chapters/{chapter_id}/changes?since_version=1`：查看修改后需要重新配音的片段。

章节分析是同步接口，整章成功后才提交结果。等待期间可用另一个请求 GET 章节状态。第一版按章节手动调用，不在 A 中另建任务队列。若以后需要整书任务，由团队约定的执行层调用分析业务函数。

## 3. 给 B 和 D 的交接

详细约定见 [接口约定](docs/接口约定.md)。

- B 用 `character_id` 绑定自己的声音档案，A 不保存声音配置。
- B 生成时记录 `chapter_id + script_version + segment.id + segment.version`，并保存实际使用的文字/角色/情绪配置快照。
- 修改后由 B 查询 changes 并决定重算；A 不调用合成或音频任务接口。
- D 根据 `needs_review` 展示疑点，保存时必须携带版本。409 应刷新数据后让用户重新确认。
- 空白片段 `speakable=false`，无需生成声音。未知角色或疑点片段应先人工核对。

## 4. 测试与评估

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

测试通过 HTTP 模型替身覆盖真实的请求、校验、数据库和编辑流程，不发送真实小说到外部，不产生模型费用。通过这些测试不代表已经验证千问的归属准确率。

服务启动后可运行只读冒烟检查：`.\.venv\Scripts\python.exe -m scripts.smoke`，验证健康检查、中文调试页及静态资源、OpenAPI，不调用模型。中文版调试页资源由本机提供，不依赖外部 CDN。

需要验证真实模型时，执行 `.\.venv\Scripts\python.exe -m scripts.verify_live --run`。此命令会创建一个两章示例项目，调用真实模型，并验证原文覆盖、角色跨章复用、人工修改与版本冲突；会消耗模型额度。结果保存在 `data/live-verification.json`。这只是小样本接入检查，不能代替正式准确率评估。

真实模型质量需在配置密钥后，用人工标注文本评估：

```powershell
.\.venv\Scripts\python.exe -m scripts.export_project 项目ID --output data/prediction.json
.\.venv\Scripts\python.exe -m scripts.evaluate --gold 人工标注.json --prediction data/prediction.json --output data/report.json
```

标注格式、指标定义见 [标注规范](docs/标注规范.md)。分析返回的 `analysis_meta` 记录模型、提示词版本、调用次数、服务商报告的 token 用量及耗时；费用以服务商实际账单为准，网络超时造成的服务端消耗可能无法统计。

《西游记》回归样本保留三轮千问实测。参见[优化对比报告](reports/xiyouji/优化对比报告.md)和[逐句对照页](reports/xiyouji/优化前后逐句对照.html)。运行 `python -m scripts.compare_xiyou` 可以在本地核对并重建对照页，不请求模型。

当前提示词为 `script-v1.6`。本版新增频道署名识别、非发言引号判断和少量类型冲突的局部纠正。频道消息保留含署名的 `raw_text`，朗读用的 `text` 只包含消息正文。少量冲突会标记复核，批量冲突、片段编号异常、角色引用无效仍触发校验失败。已有剧本不会自动更新。

见[连续三章验收对比](reports/three_chapters/优化前后对比.md)和[逐项复核页](reports/three_chapters/逐项复核.html)。保留本机 `data/three_chapters` 的原文、标注和两轮模型快照时，运行 `python -m scripts.compare_three_chapters` 可离线重建对比数据与复核页，不请求模型。

另见[四部白话小说验收报告](reports/generalization/script-v1.5/验收对比报告.md)与[优化前后对照](reports/generalization/script-v1.5/优化前后对照.html)。原始文本与模型快照保存在本机 `data/generalization`，复测库按版本隔离。保留这些文件时，运行 `python -m scripts.compare_generalization` 可从三轮原始结果离线复算。分享包只包含标注、脱离正文的指标及对照页。

剧本元数据 `analysis_meta` 会记录引号短语复核数量 `quoted_terms_for_review`、局部语境冲突数 `context_conflicts` 和同章内可能混用了群体与个人的角色列表 `mixed_speaker_ids`。片段级疑点仍通过 `needs_review` 和 `review_reason` 交给编辑器。

## 5. 代码结构

```text
app/
  main.py          HTTP 接口、导入与人工修改
  text.py          编码、章节、引号片段与位置
  llm.py           云端模型、提示词、有限重试
  analysis.py      分块分析、角色归一和原子保存
  models.py        数据表
  schemas.py       请求与模型返回的校验
  config.py        环境变量配置
  db.py            数据库初始化
scripts/           导出与离线评估
samples/           演示小说和标注格式样例
tests/             自动化回归测试
docs/              接口和标注说明
```

## 6. 当前边界

- 这是用于课程联调的单进程后端，请保持一个 Uvicorn worker；启动时会恢复上次中断的分析状态。不要多个服务进程共用同一个数据库。SQLite 文件默认在 `data/novel.db`，上传原件在 `data/uploads/`。
- 每项目同一时刻仅允许一个分析或修改操作。分析失败保留旧剧本，重启后中断任务显示失败；重新提交时整章重做，尚未实现按批次断点续跑。
- 模型请求首次失败后最多重试两次。重试仅针对网络、限流/服务端故障和输出校验失败；鉴权与普通参数错误立即失败。整章失败时之前成功的批次可能已产生费用。
- 自动划分以成对引号为主，不保证正确处理所有小说排版。无引号对白、内心独白、引用和嵌套对话需人工核对。当前编辑器接口可改片段类型、朗读文字与角色；不提供任意拆分/合并片段接口。
- 人工改动 `text` 只改变剧本文字，`raw_text/start/end` 保持原文可追溯；空 `text` 可跳过标题等不需朗读的内容。
- 已分析的后续章节不会因前章纠正而自动重新分析；前章改动会清空旧摘要，是否重做后文需人工判断。角色重命名保持 ID 不变；合并重复角色可先逐段纠正到目标角色，暂不提供批量角色合并。
- 上传限制 10 MiB；长章节按约 3000 字符一批分析，可通过 `.env` 调整。UTF-8、GB18030、带 BOM 的 UTF-16 为当前支持范围，无法确认编码时请另存为 UTF-8。
- 当前没有用户登录和项目访问权限，默认绑定本机回环地址。需要团队共享或上线时再补鉴权与部署配置。
