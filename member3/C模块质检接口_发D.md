# 韵诵千言 · 质检查询接口

D 按 B 的 `job_id` 查询任务，按 `position` 定位片段，按 `attempt` 区分候选。两个索引均从 0 开始。C 的接口只读，不触发合成或审核。

## C10 质检工作台

启动 `serve-reports` 后可以直接打开 [工作台](http://127.0.0.1:8002/workbench)。入口 `/` 和 `/workbench` 共用前端。页面不会调用审核写接口。[离线演示与操作说明](C10质检工作台.md)。

| GET 路径 | 用途 |
|---|---|
| `/api/quality/workbench` | 返回 `jobs`，每个任务包含分组、项目、章节、版本、任务模式、片段数、音频候选数、待处理数及已提交的重试次数 |
| `/api/quality/workbench/jobs/{job_id}` | 返回 `segments`。每段含所有 `takes` 和 `reviews`，按 `segment.attempt` 查找当前录音。选择了历史候选时，不能默认取最后一条 |

每条候选的 `url` 用于访问原录音，`identity.reference_scores` 用于绘制矩阵，`content.differences` 用于高亮转写，`context` 用于展示短句的辅助结论。审核是否已执行以 `reviews[].status` 为准，不能从模型建议或候选数量推断。工作台返回精简的质检字段。原有任务接口保持不变。

## 《迟到》实测快照

在 member3 目录按 [离线联调步骤](README.md#迟到离线联调) 生成报告后启动本机查询服务。

```powershell
& '.\.venv\Scripts\python.exe' -m voice_quality serve-reports --db .quality/chidao.sqlite3
```

两版的 `mode=offline`、`state=archived`，分别有 5 和 4 个候选。请按 `suggestion` 展示建议，勿将建议视为已执行审核。筛选短句用 `?issue=insufficient_audio`。第一版位置 1 可用 `compare?before=0&after=1` 对听。两版的 `diagnostic_only=true` 表示 CER 仅供参考，音色分数为空时显示“证据不足”。第二版位置 1 是另一任务的新录音，需用第二个 job_id 查询。

## C9 跨章声纹趋势

按项目和角色查询 `GET /api/quality/projects/{project_id}/characters/{character_id}/drift`。先按 [建档步骤](跨章节音色漂移.md) 把任务与章节关联。尚未建档的角色返回 404。用演练库启动时，可以直接查询 `/api/quality/projects/aishell3-c9-demo/characters/lead/drift`。

- 横轴用 `chapters[].ordinal`，纵轴用 `median_reference`，分数为空时留空。遇到 `reset_reason` 断开曲线，标记声音档案或评分配置变化。始终用 `chapter_id` 定位，不按版本号推算章节。
- `review_positions` 列出需要复核的片段。通过该章 `job_id` 与 `lines[].position` 查询片段历史，按 `attempt` 找到相应录音。请单独显示 `conflicts`，串角句不参与章内中位数。
- `watch` 表示首次发现整章偏移，`persistent_drift` 表示连续章节出现偏移。界面提供试听与核对角色入口。接口只读，禁止据此直接提交重试。

## C8 短句展示

片段列表的 `short_context_status` 指向当前候选的短句辅助判断，旧数据或普通长句可为空。详情见 `attempts[].quality.short_context`，对比页读取 `before.short_context` 和 `after.short_context`。各字段含义见 [短句辅助复核](INTERFACE.md#短句辅助复核)。

遇到 `role_conflict` 应优先显示“核对角色”，查询可用 `?issue=role_confusion`。普通证据不足的短句仍可用 `?issue=insufficient_audio`。若为 `consistent`，显示“声纹辅助支持，待试听”。不要用辅助分数替代正式音色分数或自动勾选通过。

## 先看演示

直接打开本地 `reports/quality_review.html` 可按状态筛选并试听 7 个候选，无需启动服务。页面展示固定的隔离演练，源音频是 B 的四角色预录样音。CAM++ 和 SenseVoice 参与了实际检测，重试前后的录音由脚本预设。

解压演示包后，在解压目录打开 PowerShell，建议使用 Python 3.12。演示只需 FastAPI 和 Uvicorn，不用下载推理权重。已装好 C 开发环境的同学可直接执行最后一行。

```powershell
python -m venv .venv
& '.\.venv\Scripts\python.exe' -m pip install 'fastapi>=0.115,<0.120' 'uvicorn>=0.30,<0.40'
& '.\.venv\Scripts\python.exe' scripts/serve_demo.py
```

演示服务监听 `http://127.0.0.1:8002`。打开 [交互文档](http://127.0.0.1:8002/docs) 或 [任务列表](http://127.0.0.1:8002/api/quality/jobs)。默认允许前端来源 `http://localhost:5173` 和 `http://127.0.0.1:5173`。在终端按 Ctrl+C 停止。演示包中的 JSON 和音频适合本组内部联调。

## 接口速查

下表均使用 GET。用第一个接口的 `items[0].job_id` 替换 `{id}`。

| 路径 | 页面用途 |
|---|---|
| `/health` | 检查服务和已归档任务数 |
| `/api/quality/jobs?limit=50&offset=0` | 任务列表，按最近入库时间倒序 |
| `/api/quality/jobs/{id}` | 通过、人工、候选和重试数 |
| `/api/quality/jobs/{id}/segments` | 原文、当前候选、音色分数、CER、问题类型、建议理由 |
| `/api/quality/jobs/{id}/segments?state=manual` | 只看待人工复核，可叠加 `character_id`、`issue`、`limit` 和 `offset` |
| `/api/quality/jobs/{id}/segments/{position}` | 所有候选、逐字差异、音频地址、审核回执 |
| `/api/quality/jobs/{id}/segments/{position}/compare?before=0&after=1` | 对比两版指标和两次生成之间的操作。默认首版对最后一次生成 |

```javascript
const base = 'http://127.0.0.1:8002'
async function read(path) {
  const response = await fetch(base + path)
  if (!response.ok) throw new Error('质检接口返回 ' + response.status)
  return response.json()
}
const { items } = await read('/api/quality/jobs')
if (items.length) {
  const prefix = '/api/quality/jobs/' + encodeURIComponent(items[0].job_id)
  const pending = await read(prefix + '/segments?state=manual')
  const first = pending.items[0]
  if (first) {
    const detail = await read(prefix + '/segments/' + first.position)
    const active = detail.attempts.find(x => x.attempt === first.attempt)
    const src = active?.audio_url ? new URL(active.audio_url, base).href : null
    console.log(detail.reviews, src)
  }
}
```

## 展示规则

- `mode=replay` 表示受控演练。其 `audio_url` 是相对 C 服务的路径，重新下载时检查 WAV 的 SHA-256。缓存缺失返回空地址。正式任务返回 B 的候选绝对地址，需要浏览器能访问 B。
- `state` 表示已记录的处理状态。`review` 待审核，`manual` 待人工，`accepted` 已通过，`pending` 待生成。`suggestion` 是模型建议。只在 `reviews[].status=submitted` 时将决定视为 B 已接收。冲突和预览不计入重试。
- 当前候选取 `segment.attempt`。人工可能选中旧版，因此不能默认取最后一条。重试中若新候选还没生成，分数可能为空。请求返回归档快照，不会轮询 B。
- `self_similarity` 为原始余弦相似度。`margin` 为目标分数减去最接近的其他角色分数，负值表示更像其他角色。两者都不显示为正确概率。
- `cer` 为字符错误率，显示时乘以 100 加百分号。未测的 `null` 显示“未测”。`delta` 是后版减前版，CER 下降表示转写差异减少。例如位置 0 从 28.57% 到 0%，减少 28.57 个百分点。
- `attempts[].quality.content_check.differences` 是逐字差异，区间按规范化文本从 0 开始，右端不含。重复提示看 `possible_repeat`。
- 404 表示没有该记录，422 表示索引、比较顺序或分页参数不合法，409 表示演练音频与记录的哈希不一致。只有一版时请隐藏对比按钮。

## 联调验收

| 片段位置 | 应显示的结果 | 候选数 |
|---:|---|---:|
| 0 | 首版漏掉“还要骗我”，第二版通过 | 2 |
| 1 | 持续重复，重试两次后转人工 | 3 |
| 2 | 台词正确，音色更像角色四，直接转人工 | 1 |
| 3 | 首版通过 | 1 |

任务汇总应为 4 个片段、7 个候选、3 次重试、2 段通过、2 段待人工。接口样例见 [任务](reports/api_examples/job.json)、[片段列表](reports/api_examples/segments.json)、[待人工](reports/api_examples/manual.json)、[片段详情](reports/api_examples/segment_1.json)、[前后对比](reports/api_examples/compare.json) 和 [OpenAPI](reports/api_examples/openapi.json)。
