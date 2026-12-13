// Optional browser smoke test. Requires Playwright, Chrome and the generated C9 demo archive.
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const { pathToFileURL } = require("node:url");

async function checkOffline(p,root) {
  const page = path.join(root,"reports/live/C10/韵诵千言_C10质检工作台.html");
  await p.goto(pathToFileURL(page).href);
  await p.waitForSelector(".wave canvas:visible");
  await p.click("[data-act=info]");
  assert.equal(await p.locator("[data-job-index]").count(),2);
  await p.click('[data-job-index="1"]');
  await p.waitForFunction(()=>document.querySelector('#job').value==='1');
  await p.selectOption("#job","0");
  await p.click("[data-act=versions]");
  assert.equal(await p.locator(".version-card").count(),3);
  assert.match(await p.locator("#modal").innerText(),/3 段独立录音/);
  await p.evaluate(()=>{
    window.plays=[];
    document.addEventListener("play",e=>window.plays.push(e.target.dataset.clip),true);
  });
  await p.click("#sequence");
  await p.waitForFunction(()=>window.plays.length===3&&document.querySelector('#sequence').textContent==='连续播放');
  assert.deepEqual(await p.evaluate(()=>window.plays),["0","1","2"]);
  await p.keyboard.press("Escape");
  await p.click('.linerow[data-pos="0"]');
  await p.click("[data-act=versions]");
  assert.match(await p.locator("#modal").innerText(),/1 段独立录音/);
  await p.click("#sequence");
  await p.waitForFunction(()=>window.plays.length>=4&&document.querySelector('#sequence').textContent==='连续播放');
  assert.equal(await p.evaluate(()=>window.plays.length),4);
  await p.keyboard.press("Escape");
  await p.click("[data-view=list]");
  await p.click('.linerow[data-pos="1"]');
  await p.selectOption("#attempt","0");
  assert.ok(await p.locator(".compare mark").count()>=2);
  await p.click("[data-act=note]");
  await p.fill("#remarks","=复核测试 <b>纯文字</b>");
  await p.selectOption("#verdict",{label:"建议重录"});
  await p.click("[data-act=save]");
  await p.reload();
  await p.click("[data-view=list]");
  await p.selectOption("#filter","noted");
  assert.equal(await p.locator("#count").innerText(),"1");
  await p.selectOption("#attempt","0");
  assert.match(await p.locator(".detail").innerText(),/复核测试/);
  const downloaded=p.waitForEvent("download");
  await p.click("[data-act=export]");
  await p.click("[data-act=download]");
  const csv=fs.readFileSync(await (await downloaded).path(),"utf8");
  assert.ok(csv.includes("'=复核测试")&&csv.split("\r\n").length===6);
  await p.click("[data-act=note]");
  await p.click("[data-act=remove]");
  await p.fill("#search","不存在");
  assert.match(await p.locator("#lines").innerText(),/没有匹配/);
  await p.fill("#search","张三");
  assert.equal(await p.locator("#count").innerText(),"2");
  await p.click("[data-view=matrix]");
  await p.locator("td.target button").first().click();
  assert.match(await p.locator(".spoken").innerText(),/张三推开门/);
  await p.click("[data-view=drift]");
  await p.click("[data-track]");
  await p.click('button[data-chapter="3"]');
  assert.match(await p.locator('button.chapter.on').first().innerText(),/持续漂移/);
  await p.click('[data-project="1"]');
  await p.click('[data-view=retry]');
  assert.match(await p.locator(".timeline").innerText(),/每个分句/);
  await p.click('[data-attempt="0"]');
  assert.match(await p.locator('.compare').first().innerText(),/疑似重复/);
  await p.click('[data-project="2"]');
  await p.click('[data-view=list]');
  await p.selectOption('#filter','flag');
  assert.equal(await p.locator("#count").innerText(),"2");
  await p.click("[data-view=sound]");
  await p.click('[data-section=cast]');
  assert.equal(await p.locator('.role-option').count(),3);
  await p.click('[data-section=pair]');
  assert.equal(await p.locator("[data-sample]").count(),15);
  await p.click('[data-sample="2"]');
  await p.waitForFunction(()=>player && player.currentTime>0);
  await p.click("#bar [data-view=dashboard]");
  await p.waitForSelector(".wave canvas:visible");
  await p.click("[data-view=list]");
  for(const width of [1440,1260,1080,800,390,360]){
    await p.setViewportSize({width,height:850});
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"overflow "+width);
  }
  console.log("Offline checks passed: comparison, deduplication, filtering, notes, CSV, retry and responsive layout");
  await p.goto(pathToFileURL(path.join(root,"reports/live/C10/角色音色试听.html")).href);
  await p.waitForSelector("#wave:visible");
  assert.equal(await p.locator("[data-sample]").count(),4);
  assert.equal(await p.evaluate(async()=>{
    const context=new OfflineAudioContext(1,1,16000);
    const clips=snap.voices.flatMap(v=>v.clips);
    for(const c of clips){
      const buf=await context.decodeAudioData(await (await fetch(source(c))).arrayBuffer());
      if(Math.abs(buf.duration-c.duration)>.01 || !buf.getChannelData(0).some(x=>Math.abs(x)>.005))throw Error(c.hash);
    }
    return new Set(clips.map(c=>c.hash)).size;
  }),47);
  await p.click("#queue");
  await p.waitForFunction(()=>sampleIndex===1 && !player.paused);
  await p.click("#queue");
  assert.ok(await p.evaluate(()=>player.paused&&!playingList));
  for(const group of ["male","female"]){
    await p.click('[data-section="'+group+'"]');
    assert.equal(await p.locator(".sample-card").count(),8);
    assert.equal(await p.locator("[data-sample]").count(),16);
    await p.locator("[data-star]").first().click();
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  await p.reload();
  await p.click('[data-section=stars]');
  assert.equal(await p.locator("[data-sample]").count(),2);
  for(let i=0;i<2;i++)await p.locator("[data-star]").first().click();
  assert.equal(await p.locator("[data-sample]").count(),0);
  console.log("Voice library checks passed: 47 clips decoded, queue, filters and saved favorites");
  await checkCasting(p,root);
}

async function checkCasting(p,root){
  await p.goto(pathToFileURL(path.join(root,"reports/live/C10/智能选声.html")).href);
  await p.waitForSelector(".role-option");
  const codes=()=>p.locator(".role-option .voice-code").evaluateAll(nodes=>nodes.map(n=>n.firstChild.textContent));
  assert.equal(new Set(await codes()).size,3);
  await p.click('[data-role-index="1"]');
  assert.equal(await p.locator(".proposal").count(),3);
  assert.doesNotMatch(await p.locator(".role-option.active").innerText(),/音高偏高/);
  await p.locator(".pick-sound").nth(1).click();
  await p.waitForFunction(()=>player.currentTime>0);
  const lock=await p.locator("[data-pin]").nth(1).getAttribute("data-pin");
  await p.locator("[data-pin]").nth(1).click();
  await p.reload();
  assert.equal((await codes())[1],lock);
  await p.click('[data-role-index="1"]');
  await p.click('[data-pin]');
  await p.selectOption('#castPool','ready');
  assert.deepEqual(await codes(),["CosyVoice","SSB1020","SSB0863"]);
  const download=p.waitForEvent("download");
  await p.click("#saveCast");
  const plan=JSON.parse(fs.readFileSync(await (await download).path(),"utf8"));
  assert.equal(plan.roles[1].voice_id,"aishell_ssb1020");
  assert.ok(plan.roles.every(r=>r.status==="proposal"));
  await p.selectOption('#castPool','all');
  await p.click("#newRole");
  await p.fill("#newName","小兰");
  await p.fill("#newDesc","少女，清亮、活泼、语速快");
  await p.click("#addVoiceRole");
  assert.match(await p.locator(".top-choice").innerText(),/女声/);
  await p.fill('#description','男性，低沉、稳重、语速慢');
  await p.click('#roleForm button');
  assert.match(await p.locator(".top-choice").innerText(),/男声/);
  assert.equal(new Set(await codes()).size,4);
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await p.click("#dropRole");
  const fixture=await p.evaluate(()=>snap.casting);
  const upload=obj=>({name:'a.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(obj))});
  await p.setInputFiles('#castFiles',[upload({project_id:'other',roles:fixture.roles}),upload(fixture)]);
  await p.waitForFunction(()=>document.querySelector('#toast').textContent.includes('项目不同'));
  await p.setInputFiles('#castFiles',[upload({project_id:'new',roles:fixture.roles}),
    upload({project_id:'new',segments:fixture.segments,title:'自定义测试'})]);
  await p.waitForFunction(()=>document.querySelector('.cast-head').textContent.includes('自定义测试'));
  assert.equal((await codes()).length,3);
  assert.ok(await p.evaluate(()=>{
    const roles=Array.from({length:4},()=>({gender:'女声',description:'',lines:[]}));
    const matches=Casting.rank(roles,snap.voices,true);
    return matches.filter(x=>x.voice).length===1;
  }));
  console.log("Casting passed: task import, capacity, distinct voices, audition, lock, preferences and JSON export");
}

async function check() {
  const root = path.resolve(__dirname, "..");
  const python = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
  const code = [
    "import socket, threading, uvicorn, time, sys",
    "from voice_quality.drift import timeline",
    "from voice_quality.report_api import create_app",
    "s = socket.socket()",
    "s.bind(('127.0.0.1', 0))",
    "server = uvicorn.Server(uvicorn.Config(create_app('.quality/drift-demo.sqlite3'), log_level='warning'))",
    "t = threading.Thread(target=server.run, kwargs={'sockets':[s]}, daemon=True)",
    "t.start()",
    "while not server.started and t.is_alive(): time.sleep(.05)",
    "if not server.started: raise RuntimeError('Server did not start')",
    "print(s.getsockname()[1], flush=True)",
    "sys.stdin.readline()",
    "server.should_exit = True",
    "t.join(timeout=3)"
  ].join("\n");
  const server = spawn(path.join(root, python), ["-c", code], {
    cwd:root, stdio:["pipe","pipe","inherit"], windowsHide:true
  });
  let browser;
  try {
    const reader = createInterface({input:server.stdout});
    const first = await reader[Symbol.asyncIterator]().next();
    assert.ok(!first.done && /^\d+$/.test(first.value));
    const url = "http://127.0.0.1:" + first.value;
    browser = await chromium.launch({channel:"chrome",headless:true});
    const p = await browser.newPage({viewport:{width:1320,height:900}});
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on("pageerror",e=>errors.push(e.message));
    await p.goto(url+"/workbench");
    await p.waitForSelector(".wave canvas:visible");
    await p.click(".mainplay");
    await p.waitForFunction(()=>document.querySelector("#time").textContent!=="0.00");
    await p.locator("[data-view=drift]").click();
    await p.click('button[data-chapter="3"]');
    await p.waitForSelector('button[data-chapter="3"].on');
    assert.match(await p.locator("button.chapter.on").first().textContent(),/持续漂移/);
    await p.click('[data-act="refresh"]');
    await p.waitForSelector('button[data-chapter="3"].on');
    await checkOffline(p,root);
    assert.deepEqual(errors,[]);
    console.log("C10 browser check passed: server, audio, chart, chapter switching and refresh");
  } finally {
    server.stdin.end();
    if(browser) await browser.close();
    if(server.exitCode === null) await once(server,"exit");
  }
}
check().catch(err=>{ console.error(err);process.exitCode=1; });
