/* 全中文开发调试界面：按 OpenAPI 构建表单，接口键名和响应正文原样保留。 */
'use strict';
const $ = id => document.getElementById(id);
const examples = {
  '/projects/import': {title: '我的第一本小说', text: '第一章 出发\n张三说：“我们出发吧！”\n李四回答：“好。”'},
  '/chapters/{chapter_id}/analyze': {expected_version: 0, force: false},
  '/segments/{segment_id}': {expected_script_version: 1, emotion: 'angry', instruction: '生气地质问'},
  '/projects/{project_id}/characters': {name: '张三', description: '队长', aliases: ['老张', '张队长']},
  '/characters/{character_id}': {expected_version: 1, description: '补充人物身份与关系'},
};
const parameterLabels = {project_id: '项目编号', chapter_id: '章节编号', segment_id: '片段编号',
  character_id: '角色编号', offset: '跳过条数', limit: '返回条数', since_version: '起始版本', file: '小说 TXT 文件', title: '小说名称'};
const locationLabels = {path: '路径参数', query: '查询参数', header: '请求头'};
const states = new Map();
let schema;
let operations = [];
let current;

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined && text !== null) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function resolve(value) {
  if (value?.$ref) return schema.components.schemas[value.$ref.split('/').pop()];
  return value || {};
}

function scalar(value) {
  value = resolve(value);
  if (value.anyOf) return resolve(value.anyOf.find(s => s.type !== 'null') || value.anyOf[0]);
  return value;
}

function getState(operation) {
  if (!states.has(operation.key)) {
    const values = {};
    for (const parameter of operation.spec.parameters || []) {
      values[parameter.name] = parameter.schema?.default ?? '';
    }
    states.set(operation.key, {values, body: JSON.stringify(examples[operation.path] || {}, null, 2), files: {}, pending: false});
  }
  return states.get(operation.key);
}

function drawNavigation() {
  const filter = $('search').value.trim().toLowerCase();
  const matches = operations.filter(op => `${op.title} ${op.path} ${op.group}`.toLowerCase().includes(filter));
  const navigation = $('navigation');
  navigation.replaceChildren();
  for (const group of [...new Set(matches.map(op => op.group))]) {
    const items = matches.filter(op => op.group === group);
    const heading = node('p', group, 'nav-group-title');
    heading.append(node('span', String(items.length)));
    navigation.append(heading);
    for (const operation of items) {
      const button = node('button', null, 'nav-link' + (current?.key === operation.key ? ' active' : ''));
      button.type = 'button';
      button.title = operation.path;
      button.setAttribute('aria-current', current?.key === operation.key ? 'page' : 'false');
      button.append(node('span', operation.method.toUpperCase(), 'mini-method ' + operation.method), node('span', operation.title));
      button.addEventListener('click', () => selectOperation(operation));
      navigation.append(button);
    }
  }
  if (!matches.length) navigation.append(node('p', '没有找到匹配的接口', 'loading'));
}

function makeField(name, specification, required, location, state, file = false) {
  const type = scalar(specification);
  const wrapper = node('div', null, 'form-field');
  const label = node('label', null, 'field-label');
  const id = `parameter-${name}`;
  label.htmlFor = id;
  label.append(node('span', parameterLabels[name] || specification.title || name));
  if (required) label.append(node('span', ' *', 'required'));
  label.append(node('code', name));
  if (location) label.append(node('span', location, 'location-badge'));
  const input = node('input');
  input.id = id;
  input.name = name;
  input.required = required;
  input.type = file ? 'file' : type.type === 'integer' || type.type === 'number' ? 'number' : 'text';
  if (file) {
    input.accept = '.txt,text/plain';
    // 浏览器不允许回填文件选择框，因此文件字段在每次切换接口后需要重新选择。
    delete state.files[name];
    input.addEventListener('change', () => { state.files[name] = input.files[0]; });
  } else {
    input.value = state.values[name] ?? type.default ?? '';
    state.values[name] = input.value;
    input.placeholder = location === '路径参数' ? `粘贴${parameterLabels[name] || name}` : required ? '请填写' : '选填，可留空';
    if (type.minimum !== undefined) input.min = type.minimum;
    if (type.maximum !== undefined) input.max = type.maximum;
    if (type.type === 'integer') input.step = '1';
    input.addEventListener('input', () => { state.values[name] = input.value; });
  }
  wrapper.append(label, input);
  const description = specification.description;
  if (description) wrapper.append(node('p', description, 'field-help'));
  return wrapper;
}

function drawReference(definition) {
  const properties = definition?.properties || {};
  const rows = $('field-rows');
  rows.replaceChildren();
  for (const [name, field] of Object.entries(properties)) {
    const row = node('tr');
    const nameCell = node('td');
    nameCell.append(node('code', name));
    row.append(nameCell, node('td', field.title || parameterLabels[name] || name),
      node('td', definition.required?.includes(name) ? '必填' : '选填'), node('td', field.description || '—'));
    rows.append(row);
  }
  $('field-reference').classList.toggle('hidden', !Object.keys(properties).length);
}

function selectOperation(operation) {
  current = operation;
  const state = getState(operation);
  const spec = operation.spec;
  $('endpoint').classList.remove('hidden');
  $('endpoint-title').textContent = operation.title;
  $('endpoint-group').textContent = `${operation.group} / 接口详情`;
  $('endpoint-method').textContent = operation.method.toUpperCase();
  $('endpoint-method').className = 'method ' + operation.method;
  $('endpoint-path').textContent = operation.path;
  $('endpoint-description').textContent = spec.description || '填写下面的参数，发送请求即可查看接口结果。';
  $('analysis-notice').classList.toggle('hidden', !operation.path.endsWith('/analyze'));
  $('form-error').classList.add('hidden');
  $('parameter-fields').replaceChildren();
  $('request-body').replaceChildren();
  for (const parameter of spec.parameters || []) {
    const field = {...resolve(parameter.schema), description: parameter.description};
    $('parameter-fields').append(makeField(parameter.name, field, parameter.required,
      locationLabels[parameter.in] || parameter.in, state));
  }
  const content = spec.requestBody?.content;
  let definition;
  if (content?.['multipart/form-data']) {
    definition = resolve(content['multipart/form-data'].schema);
    for (const [name, field] of Object.entries(definition.properties || {})) {
      const type = scalar(field);
      $('request-body').append(makeField(name, field, definition.required?.includes(name), '上传表单', state, type.format === 'binary'));
    }
  } else if (content?.['application/json']) {
    definition = resolve(content['application/json'].schema);
    const label = node('label', '请求正文（JSON）', 'field-label');
    label.htmlFor = 'json-body';
    label.append(node('span', ' *', 'required'));
    const textarea = node('textarea');
    textarea.id = 'json-body';
    textarea.value = state.body;
    textarea.required = true;
    textarea.spellcheck = false;
    textarea.setAttribute('aria-describedby', 'body-help');
    textarea.addEventListener('input', () => { state.body = textarea.value; });
    const help = node('p', '已填入示例。按需修改字段值；双引号、逗号等 JSON 格式需保留。字段中文说明见页面下方。', 'field-help');
    help.id = 'body-help';
    $('request-body').append(label, textarea, help);
  }
  if (!(spec.parameters || []).length && !content) {
    $('parameter-fields').append(node('p', '此接口不需要填写参数，可直接发送请求。', 'no-params'));
  }
  drawReference(definition);
  drawNavigation();
  drawResponse(operation);
}

function drawResponse(operation) {
  if (current?.key !== operation.key) return;
  const state = getState(operation);
  $('send-request').disabled = state.pending;
  $('send-request').textContent = state.pending ? '请求处理中，请稍候…' : '发送请求';
  $('reset-form').disabled = state.pending;
  $('copy-response').textContent = '复制结果';
  $('copy-response').disabled = !state.response;
  $('empty-response').classList.toggle('hidden', Boolean(state.response));
  $('response-body').classList.toggle('hidden', !state.response);
  $('response-meta').classList.toggle('hidden', !state.response);
  $('request-url').classList.toggle('hidden', !state.response);
  $('response-headers').classList.toggle('hidden', !state.response?.headers);
  if (!state.response) return;
  const result = state.response;
  const badge = node('span', result.error ? '连接失败' : `${result.status} · ${result.ok ? '请求成功' : '请求失败'}`,
    'response-state' + (result.ok ? '' : ' error'));
  $('response-meta').replaceChildren(badge, node('span', `耗时 ${result.elapsed} 秒`));
  $('request-url').textContent = result.url;
  $('response-body').textContent = result.text;
  $('response-headers').querySelector('pre').textContent = result.headers || '';
}

$('request-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!current) return;
  const operation = current;
  const state = getState(operation);
  if (state.pending) return;
  const parameters = operation.spec.parameters || [];
  let path = operation.path;
  const query = new URLSearchParams();
  for (const parameter of parameters) {
    const value = String(state.values[parameter.name] ?? '').trim();
    if (parameter.in === 'path') path = path.replace(`{${parameter.name}}`, encodeURIComponent(value));
    if (parameter.in === 'query' && value !== '') query.set(parameter.name, value);
  }
  const options = {method: operation.method.toUpperCase(), headers: {'Accept': 'application/json'}};
  const content = operation.spec.requestBody?.content;
  $('form-error').classList.add('hidden');
  if (content?.['application/json']) {
    try {
      const body = JSON.parse(state.body);
      if (!body || Array.isArray(body) || typeof body !== 'object') throw new Error('object required');
      options.body = JSON.stringify(body);
      options.headers['Content-Type'] = 'application/json';
    } catch {
      $('form-error').textContent = '请求正文必须是合法的 JSON 对象，请检查双引号、逗号和大括号。';
      $('form-error').classList.remove('hidden');
      return;
    }
  } else if (content?.['multipart/form-data']) {
    const body = new FormData();
    const fields = resolve(content['multipart/form-data'].schema).properties || {};
    for (const [name, field] of Object.entries(fields)) {
      if (scalar(field).format === 'binary') {
        if (state.files[name]) body.append(name, state.files[name]);
      } else if (String(state.values[name] ?? '').trim() !== '') body.append(name, state.values[name]);
    }
    options.body = body;
  }
  const url = new URL('.' + path, window.location.href);
  url.search = query.toString();
  state.pending = true;
  state.response = undefined;
  drawResponse(operation);
  const started = performance.now();
  try {
    const response = await fetch(url, options);
    const text = await response.text();
    let formatted = text;
    try { formatted = JSON.stringify(JSON.parse(text), null, 2); } catch { /* 非 JSON 响应原样显示。 */ }
    state.response = {url: url.href, status: response.status, ok: response.ok, text: formatted,
      headers: [...response.headers].map(([key, value]) => `${key}: ${value}`).join('\n')};
  } catch {
    state.response = {url: url.href, ok: false, error: true, text: '无法连接本机后端。请确认服务窗口仍在运行，然后重新发送请求。'};
  } finally {
    state.pending = false;
    state.response.elapsed = ((performance.now() - started) / 1000).toFixed(2);
    drawResponse(operation);
  }
});

$('reset-form').addEventListener('click', () => {
  if (!current || getState(current).pending) return;
  states.delete(current.key);
  selectOperation(current);
});
$('search').addEventListener('input', drawNavigation);
$('start-import').addEventListener('click', () => {
  const operation = operations.find(op => op.path === '/projects/import-file');
  if (operation) {
    $('search').value = '';
    selectOperation(operation);
    $('endpoint').scrollIntoView({behavior: 'smooth', block: 'start'});
  }
});
$('copy-response').addEventListener('click', async () => {
  const state = current && getState(current);
  if (!state?.response) return;
  try {
    await navigator.clipboard.writeText(state.response.text);
    $('copy-response').textContent = '已复制';
  } catch {
    $('copy-response').textContent = '请选中正文后复制';
  }
});

(async function initialize() {
  try {
    const response = await fetch('./openapi.json');
    if (!response.ok) throw new Error('schema unavailable');
    schema = await response.json();
    for (const [path, item] of Object.entries(schema.paths)) {
      for (const [method, spec] of Object.entries(item)) {
        if (!['get', 'post', 'patch', 'put', 'delete'].includes(method)) continue;
        operations.push({path, method, spec, key: method + path, title: spec.summary || path, group: spec.tags?.[0] || '其他接口'});
      }
    }
    selectOperation(operations.find(op => op.path === '/health') || operations[0]);
  } catch {
    $('load-error').textContent = '接口文档加载失败，请确认后端正常运行并刷新页面。';
    $('load-error').classList.remove('hidden');
    $('navigation').replaceChildren(node('p', '暂时无法加载接口列表', 'loading'));
  }
  try {
    const response = await fetch('./health');
    if (!response.ok) throw new Error('health unavailable');
    const status = await response.json();
    $('health-status').textContent = `● 服务正常 · ${status.llm_model} · ${status.llm_configured ? '密钥已配置' : '密钥未配置'}`;
  } catch {
    $('health-status').textContent = '服务连接异常，请检查后端';
  }
})();
