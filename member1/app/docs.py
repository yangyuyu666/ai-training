"""中文开发调试页；只补充 OpenAPI 文档信息，不更改接口参数名。"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


ASSETS = Path(__file__).parent / 'static' / 'docs'
SUMMARIES = {
    'health': '检查服务状态',
    'import_text': '粘贴文字导入小说',
    'import_file': '上传 TXT 小说',
    'list_projects': '查看小说项目列表',
    'get_project': '查看项目与完整原文',
    'list_chapters': '查看小说章节列表',
    'get_chapter': '查看章节原文与状态',
    'analyze': '使用 AI 分析章节',
    'get_script': '查看章节剧本',
    'patch_segment': '修改剧本片段',
    'list_characters': '查看角色与别名',
    'create_character': '新建角色',
    'patch_character': '修改角色资料',
    'changes': '查看待重算片段',
    'history': '查看剧本修改历史',
}
LABELS = {
    'project_id': ('项目编号', '导入小说后返回的项目 id。'),
    'chapter_id': ('章节编号', '从章节列表中复制章节 id。'),
    'segment_id': ('片段编号', '从章节剧本中复制片段 id。'),
    'character_id': ('角色编号', '从角色列表中复制角色 id，同一项目内使用。'),
    'offset': ('跳过条数', '分页时跳过前面多少条记录，首次查询填 0。'),
    'limit': ('返回条数', '本次最多返回多少条记录。'),
    'since_version': ('起始版本', '查看该剧本版本之后的变化，填 0 可查看全部变化。'),
    'title': ('小说名称', '项目显示的小说名称；上传文件时可省略，默认取文件名。'),
    'text': ('文字内容', '导入时填小说原文；修改片段时填用于朗读的剧本文字。'),
    'file': ('小说 TXT 文件', '选择 UTF-8、GB18030 或带 BOM 的 UTF-16 文本，最大 10 MiB。'),
    'expected_version': ('当前版本号', '首次分析填 0；重新分析或修改角色时填查询得到的当前版本号。'),
    'expected_script_version': ('当前剧本版本', '填写查询剧本时返回的 script_version，避免覆盖别人的修改。'),
    'force': ('强制重新分析', '已有剧本时才需要设为 true，会替换该章原来的剧本和人工修改。'),
    'type': ('片段类型', 'narration 表示旁白，dialogue 表示人物对白。'),
    'emotion': ('情绪', 'neutral 平静；happy 喜悦；sad 悲伤；angry 愤怒；fearful 恐惧；surprised 惊讶。'),
    'intensity': ('情绪强度', '0 到 1，数值越大表示表达越强烈。'),
    'instruction': ('表达要求', '例如“平静叙述”或“生气地质问”。'),
    'needs_review': ('需要人工复核', 'true 表示这段仍需人工确认，false 表示已确认。'),
    'review_reason': ('复核原因', '说明说话人、情绪或原文边界存在什么疑点。'),
    'name': ('角色姓名', '角色的统一名称，例如“张三”。'),
    'description': ('角色描述', '人物身份、特征与关系等文字说明。'),
    'aliases': ('角色别名', '同一人的固定别名数组，例如 ["老张", "张队长"]。'),
}
TITLES = {
    'TextImport': '粘贴文字导入参数', 'AnalyzeRequest': '章节分析参数',
    'SegmentPatch': '剧本片段修改参数', 'CharacterCreate': '新建角色参数',
    'CharacterPatch': '角色资料修改参数', 'HTTPValidationError': '请求校验错误',
    'ValidationError': '字段校验错误',
}


def install_chinese_docs(app: FastAPI):
    for route in app.routes:
        if route.name in SUMMARIES:
            route.summary = SUMMARIES[route.name]
    original_openapi = app.openapi

    def chinese_openapi():
        schema = original_openapi()
        for item in schema['paths'].values():
            for operation in item.values():
                if not isinstance(operation, dict):
                    continue
                for parameter in operation.get('parameters', []):
                    if parameter['name'] in LABELS:
                        title, description = LABELS[parameter['name']]
                        parameter['description'] = description
                        parameter['schema']['title'] = title
                for code, response in operation.get('responses', {}).items():
                    if code.startswith('2'):
                        response['description'] = '请求成功'
                    elif code == '422':
                        response['description'] = '请求参数不符合要求'
        for name, definition in schema.get('components', {}).get('schemas', {}).items():
            if name in TITLES:
                definition['title'] = TITLES[name]
            for field, specification in definition.get('properties', {}).items():
                if field in LABELS:
                    specification['title'], specification['description'] = LABELS[field]
        return schema

    app.openapi = chinese_openapi
    app.mount('/docs-assets', StaticFiles(directory=ASSETS), name='docs-assets')

    @app.get('/docs', include_in_schema=False)
    def chinese_docs():
        return FileResponse(ASSETS / 'index.html', media_type='text/html', headers={'Cache-Control': 'no-store'})
