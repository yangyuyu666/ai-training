# 韵诵千言 · D 模块统一前端 (`member4/`)

`member4/` 是 AI 多角色有声小说平台（**韵诵千言**）的统一前端工作台，整合了仓库内 A、B、C 三个后端模块的接口约定与联调规范，不修改 `member1/`、`member2/`、`member3/` 的任何代码。

## 功能页面

1. **总览工作台 (`总览工作台`)**：展示 A → B → C → 成品导出的全链路状态、三端 `/health` 实时探测以及最近项目与任务入口。
2. **剧本工坊 (`剧本工坊 · A 模块`)**：
   - 支持粘贴文本（`POST /projects/import`）或上传 `.txt`（`POST /projects/import-file`）。
   - 章节状态追踪、触发 `POST /chapters/{id}/analyze`（含 `force: true` 覆盖重分析）。
   - 使用 Unicode 码点切片（`Array.from().slice(start, end)`）精确追溯原文位置。
   - 片段人工修正（`PATCH /segments/{id}`），携带 `expected_script_version` 并在 `409 VERSION_CONFLICT` 时提示刷新。
   - 集成版本历史（`/history`）、待重算变更查询（`/changes?since_version=N`）以及一键导出 B 任务 JSON。
3. **角色与音色 (`角色与音色 · A + B + C11`)**：
   - 查看并维护项目角色与别名（含 `409` 版本与重名冲突提示；系统旁白 `narrator` 与未知 `unknown` 锁定不可编辑）。
   - 试听 B 模块音色参考原音（`/voices/{voice_id}/preview`），配置角色与音色的映射绑定（`PUT /projects/{project_id}/bindings/{character_id}`）。
   - 支持导入 C11 智能选声导出的方案 JSON，核对 `status=proposal` 与参考 SHA-256 后一键应用绑定。
4. **配音与导出 (`配音与导出 · B 模块`)**：
   - 支持**在线章节提交**（`POST /chapters/{chapter_id}/jobs?expected_version=N`）与**离线快照提交**（`POST /jobs`）。
   - 任务队列状态追踪、取消/恢复、缓存命中统计、逐句历史候选 WAV 试听，以及完成后整章 WAV/MP3 导出与试听。
   - 遵循《ABCD 真实配音闭环联调清单》，B 审核写回默认处于**只读保护状态**（防止与 C 命令行冲突），可在「服务连接与设置」中解锁后提交 `accept` / 单项 `retry` / `manual`。
5. **质检与漂移 (`质检与漂移 · C 模块`)**：
   - 对接 C 只读质检报告服务（`/api/quality/jobs`），默认展示当前选用候选 `segment.attempt`。
   - 展示 SenseVoice 逐字差异高亮（漏读/多读/错读/疑似重复 `possible_repeat`）、CAM++ 角色声纹相似度矩阵（原始余弦值、负余量警告）、C8 短句上下文辅助复核与前后候选对比（`compare`）。
   - 支持当前浏览器本地试听笔记与符合 C10 规范的 CSV 全量报告导出（0 基 `position`/`attempt`）。
   - 提供 **C9 跨章声纹趋势** 子视图（`/api/quality/projects/{project_id}/characters/{character_id}/drift`），遇到 `reset_reason` 自动断开曲线并单独标示串角片段。

## 本地运行与构建

环境要求：Node.js 20+（推荐 22/24）。在 `member4` 目录执行：

```powershell
npm install
npm run dev
```

默认监听 `http://127.0.0.1:5173`（与 `member1` 和 `member3` 默认允许的 CORS 来源 `http://127.0.0.1:5173` / `http://localhost:5173` 一致）。

常用命令：

```powershell
npm test       # 运行契约单元测试 (Vitest)
npm run build  # TypeScript 类型检查 + 生产构建 (dist/)
```

## 联调说明（Demo 模式 vs Live 模式）

- **演练数据 (Demo)**：页面顶部默认开启内置演练数据，完整覆盖《迟到》两版剧本、B 缓存复用任务、C 四角色演练回放及 C9 六章声纹漂移，无需启动后端即可体验与演示。
- **联调服务 (Live)**：点击顶部切换至「联调服务 (Live)」，推荐保持 **Vite 同源代理 (`/proxy/a`, `/proxy/b`, `/proxy/c`)** 模式：
  - 由于 `member2/voice_backend/service.py` 未配置 CORS 中间件，使用 `/proxy/b` 可避免浏览器跨域拦截，无需修改 `member2` 代码。
  - 若后端运行在非默认端口或局域网其他机器，可复制 `.env.example` 为 `.env.local` 并修改 `VITE_A_TARGET`、`VITE_B_TARGET`、`VITE_C_TARGET` 后重启 `npm run dev`。
