'use strict';
const $ = id => document.getElementById(id);
const hash = new URLSearchParams(location.hash.slice(1));
let token = hash.get('token') || sessionStorage.getItem('lemvo-demonstration-token') || '';
let latest = null;
let selectedRun = new URLSearchParams(location.search).get('run') || hash.get('run') || '';
let activeRun = '';
let activeState = 'unknown';

function fileRun() {
  return replay?.data?._runId || latest?._runId || selectedRun || activeRun || '';
}

function fileUrl(name, run) {
  return '/api/research-demo/file?name='+encodeURIComponent(name)+'&run='+encodeURIComponent(run);
}

async function refreshHistory() {
  const history = await api('/api/research-demo/history');
  activeRun = typeof history.active_run === 'string' ? history.active_run : (history.active_run?.id || '');
  activeState = history.active_state || 'idle';
  const runs = Array.isArray(history.runs) ? history.runs : [];
  const select = $('run-history');
  select.replaceChildren(new Option('当前实时运行'+(activeState==='running'?' · 正在研究':''),''));
  for (const run of runs) {
    if (!run || !run.id) continue;
    const title = (run.goal || run.id).replace(/\s+/g,' ');
    const option = new Option([eventTime(run.started),states[run.state]||run.state,title.slice(0,48)].filter(Boolean).join(' · '),run.id);
    option.title = run.goal || run.id;
    select.append(option);
  }
  if (selectedRun && !runs.some(run => run.id===selectedRun)) {
    select.append(new Option('所选运行 · '+selectedRun,selectedRun));
  }
  select.value = selectedRun;
  $('history-hint').textContent = selectedRun ? (activeState==='running'?'正在查看历史记录；当前研究继续运行。':'正在查看已保存的真实研究记录。') : '选择历史记录不会影响当前研究。';
}

let replay = null;
let replayTimer = null;
let replayPaused = false;
let polling = false;
let submitting = false;
let currentProject = '';
let fileListKey = '';
let imageKey = '';
let lastFileRefresh = 0;
const stageLabels = {goal:'理解问题',literature:'寻找论文',data:'获取数据',baseline:'建立基线',inner:'内循环 · 构建与实验',outer:'外循环 · 思考与修订',results:'形成发现'};
const states = {idle:'准备就绪',running:'Agent 正在研究',completed:'本轮研究完成',error:'研究执行遇到错误'};
const escape = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

function rememberToken(value) {
  token = value.trim();
  if (token) sessionStorage.setItem('lemvo-demonstration-token', token);
  $('workbench-link').href = '/#token=' + encodeURIComponent(token);
  $('monitor-link').href = '/monitor#token=' + encodeURIComponent(token);
}

async function api(path, options = {}) {
  const response = await fetch(path, {...options, headers:{
    Authorization:'Bearer ' + token,
    ...(options.body ? {'Content-Type':'application/json'} : {}),
    ...(options.headers || {})
  }});
  let data;
  try { data = await response.json(); }
  catch { throw new Error('服务返回了无法读取的响应（HTTP ' + response.status + '）。'); }
  if (!response.ok) {
    if (response.status === 401 && !$('auth-dialog').open) $('auth-dialog').showModal();
    throw new Error(data.error || data.detail || '请求失败（HTTP ' + response.status + '）。');
  }
  return data;
}

function eventTime(value) {
  if (value === undefined || value === null) return '';
  const numeric = Number(value);
  const d = Number.isFinite(numeric) && String(value).trim() !== '' ?
    new Date(numeric < 1e12 ? numeric * 1000 : numeric) : new Date(value);
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleTimeString([], {hour12:false});
}

function artifactNames(event) {
  const source = event.artifact;
  if (typeof source === 'string') return [source];
  if (Array.isArray(source)) return source.filter(item => typeof item === 'string');
  return [];
}

function resultRows(value, path = '', rows = []) {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    for (const [key,item] of Object.entries(value)) resultRows(item,path ? path+' / '+key:key,rows);
  } else if (typeof value === 'number' && /acc|accuracy|score|loss|gain|delta|difference/i.test(path) &&
             !/prediction|matrix|seed|size|time|replicate/i.test(path)) {
    let display = Number(value.toFixed(4));
    if (/delta|difference|gain/i.test(path) && /acc|accuracy|pp/i.test(path)) {
      display = Number(value.toFixed(4)) + (/pp/i.test(path) ? ' 个百分点' : '（原始值；单位见结果文件）');
    } else if (/acc|accuracy/i.test(path) && value >= 0 && value <= 1) display = (value*100).toFixed(2)+'%';
    rows.push([path,display]);
  }
  return rows;
}

function label(path) {
  const words = {test:'测试集',dev:'开发集',development:'开发集',baseline:'基线',selected:'选中方案',
    winner:'选中方案',clear:'清晰图片',clean:'清晰图片',blurred:'模糊图片',blur_augmented:'模糊增强',
    clear_accuracy:'清晰准确率',clean_accuracy:'清晰准确率',blur_accuracy:'模糊准确率',
    blurred_accuracy:'模糊准确率',accuracy:'准确率'};
  return path.split(' / ').map(item => words[item] || item).join(' / ');
}

async function loadFile() {
  const name = $('files').value;
  if (!name) return;
  const run = fileRun();
  try {
    const response = await fetch(fileUrl(name,run), {
      headers:{Authorization:'Bearer '+token}
    });
    if (!response.ok) throw new Error('读取文件失败（HTTP '+response.status+'）。');
    const text = await response.text();
    if (run===fileRun() && name===$('files').value) $('file-view').textContent = text;
  } catch (error) { if(run===fileRun()) $('file-view').textContent = error.message; }
}

async function imageUrl(name) {
  const run = fileRun();
  const response = await fetch(fileUrl(name,run), {
    headers:{Authorization:'Bearer '+token}
  });
  if (!response.ok) throw new Error('无法读取图表 '+name);
  return URL.createObjectURL(await response.blob());
}

let displayedImageUrls = [];
async function renderImages(names, key) {
  if (key === imageKey) return;
  imageKey = key;
  try {
    const urls = await Promise.all(names.map(imageUrl));
    if (key !== imageKey) { urls.forEach(url => URL.revokeObjectURL(url)); return; }
    displayedImageUrls.forEach(url => URL.revokeObjectURL(url));
    displayedImageUrls = urls;
    $('plots').replaceChildren();
    names.forEach((name,index) => {
      const image = document.createElement('img');
      image.src = urls[index];
      image.alt = name;
      $('plots').append(image);
    });
  } catch {
    if (imageKey===key) imageKey = '';
  }
}

function visibleData() {
  if (!replay) return latest;
  const events = replay.data.events.slice(0,replay.cursor);
  const finished = replay.cursor >= replay.data.events.length;
  const showFinal = finished || events.some(event => event.stage === 'results');
  const knownFiles = [...new Set(events.flatMap(artifactNames))];
  return {...replay.data,events,files:showFinal?replay.data.files:knownFiles,
    results:showFinal?replay.data.results:null,findings:showFinal?replay.data.findings:'',
    replayFinished:finished};
}

function render() {
  const data = visibleData();
  if (!data) return;
  const events = Array.isArray(data.events) ? data.events : [];
  const last = events[events.length-1];
  const observed = new Set(events.map(event => event.stage));
  const busy = activeState === 'running';
  const viewRunning = data.state === 'running';
  $('start').disabled = busy || submitting || activeState === 'unknown';
  $('goal').disabled = busy;
  $('start').firstChild.textContent = busy ? '研究正在进行 ' : '开始实时研究 ';
  $('status').className = 'status' + (data.state==='error'?' error':viewRunning&&!replay?' running':'');
  $('status').querySelector('span').textContent = replay ?
    (data.replayFinished?'真实轨迹回放结束':replayPaused?'回放已暂停':'正在回放真实轨迹') :
    (states[data.state] || data.state || '准备就绪');
  $('elapsed').textContent = replay ? replay.cursor+' / '+replay.data.events.length+' 条事件' :
    (data.elapsed !== undefined ? Math.floor(data.elapsed)+' 秒' : '');
  $('replay-note').hidden = !replay;
  $('replay').disabled = !(latest?.events?.length);
  $('pause').hidden = !replay || data.replayFinished;
  $('pause').textContent = replayPaused ? '继续回放' : '暂停';
  $('live').hidden = !replay;
  $('timeline-hint').textContent = replay ? '已记录事件回放' : '实时更新';
  $('event-count').textContent = events.length ? events.length+' 条真实事件' : '等待首次事件';
  $('active-stage').textContent = last ? (stageLabels[last.stage] || last.stage || '研究推进') : '等待推进';
  $('current-message').textContent = last?.message || '研究开始后，这里会显示实际发生的操作。';
  const actualActions = Array.isArray(data.actions) ? data.actions.filter(action => typeof action === 'string').slice(-4) : [];
  $('actual-actions').textContent = actualActions.length ? actualActions.join('\n\n') : '等待首条 CLI 操作。';
  $('actual-action-label').textContent = replay ? '该轮 CLI 操作记录' : '当前实际操作';

  document.querySelectorAll('[data-stage]').forEach(node => {
    node.classList.toggle('seen',observed.has(node.dataset.stage));
    node.classList.toggle('active',last?.stage===node.dataset.stage);
  });
  $('loops').classList.toggle('inner-active',last?.stage==='inner'||last?.stage==='baseline');
  $('loops').classList.toggle('outer-active',last?.stage==='outer');
  const innerCount=events.filter(event=>event.stage==='inner').length;
  const outerCount=events.filter(event=>event.stage==='outer').length;
  $('loop-observation').textContent = innerCount||outerCount ?
    '已观察：'+innerCount+' 条实验事件 · '+outerCount+' 条思考事件' : '等待真实实验事件';
  const timeline = $('timeline');
  const nearBottom = timeline.scrollHeight-timeline.scrollTop-timeline.clientHeight<80;
  timeline.innerHTML = events.slice(-50).map(event => {
    const artifacts = artifactNames(event);
    return '<div class="timeline-entry"><div class="entry-top"><strong>'+
      escape(stageLabels[event.stage]||event.stage||'研究事件')+'</strong><span>'+escape(eventTime(event.at))+
      '</span></div><p>'+escape(event.message||'')+'</p>'+artifacts.map(name =>
      '<a href="#" data-artifact="'+escape(name)+'">'+escape(name)+'</a>').join(' · ')+'</div>';
  }).join('') || '<p class="empty">等待本轮研究。</p>';
  if (nearBottom) timeline.scrollTop=timeline.scrollHeight;
  if (currentProject!==data.project) {
    currentProject=data.project;
    fileListKey='';
    imageKey='';
    $('file-view').textContent='等待 Agent 生成文件。';
    $('plots').replaceChildren();
    displayedImageUrls.forEach(url=>URL.revokeObjectURL(url));
    displayedImageUrls=[];
  }
  $('project').textContent=data.project||'';
  $('findings').textContent=data.findings||'等待研究形成结论。';
  $('findings').classList.toggle('empty',!data.findings);
  const result=data.results;
  $('raw-details').hidden=!result;
  $('result-status').textContent=result?'来自本轮实际输出':'等待结果';
  if (result) {
    const rows=resultRows(result), testRows=rows.filter(row=>/^test|test/i.test(row[0]));
    const shown=testRows.length?testRows:rows;
    $('metrics').className='';
    $('metrics').innerHTML=shown.length?'<table>'+shown.slice(0,12).map(([key,value])=>
      '<tr><td>'+escape(label(key))+'</td><td>'+escape(value)+'</td></tr>').join('')+'</table>':
      '<p class="empty">结果文件已生成，可展开查看原始证据。</p>';
    $('raw-results').textContent=JSON.stringify(result,null,2);
  } else {
    $('metrics').className='empty';
    $('metrics').textContent='结果由本轮实验产生。';
  }
  const files=(Array.isArray(data.files)?data.files:[]).filter(name=>typeof name==='string');
  const textual=files.filter(name=>/\.(py|md|json|yaml|yml|txt)$/i.test(name));
  const fk=JSON.stringify(textual);
  if (fileListKey!==fk) {
    const old=$('files').value;
    $('files').replaceChildren(new Option('选择文件查看',''));
    textual.forEach(name=>$('files').append(new Option(name,name)));
    if (textual.includes(old)) $('files').value=old;
    else if (textual.some(name=>name.endsWith('.py'))) $('files').value=textual.find(name=>name.endsWith('.py'));
    fileListKey=fk;
    if ($('files').value) loadFile();
    else $('file-view').textContent='等待该阶段生成文件。';
  } else if (!replay&&viewRunning&&$('files').value&&Date.now()-lastFileRefresh>5000) {
    lastFileRefresh=Date.now();
    loadFile();
  }
  $('file-count').textContent=textual.length?textual.length+' 个文件':'';
  const pictures=files.filter(name=>/\.png$/i.test(name)).slice(0,3);
  const ik=JSON.stringify([data.project,pictures,replay?'replay':viewRunning?Math.floor((data.elapsed||0)/10):'complete']);
  renderImages(pictures,ik);
  if (data.state==='error' && data.error) {
    $('goal-error').textContent=String(data.error);
    $('goal-error').hidden=false;
  }
}

async function poll() {
  if (polling||!token) return;
  polling=true;
  const requestedRun=selectedRun;
  try {
    try { await refreshHistory(); }
    catch (error) {
      if (selectedRun) activeState='unknown';
      $('history-hint').textContent='历史记录暂不可用：'+error.message;
    }
    const path='/api/research-demo'+(requestedRun?'?run='+encodeURIComponent(requestedRun):'');
    const data=await api(path);
    if (requestedRun!==selectedRun) return;
    if (!requestedRun && activeState==='unknown') activeState=data.state||'idle';
    latest={...data,_runId:requestedRun||activeRun,events:Array.isArray(data.events)?data.events:[],files:Array.isArray(data.files)?data.files:[]};
    if (!$('goal').value.trim() && data.goal) $('goal').value=data.goal;
    render();
  } catch (error) {
    $('goal-error').textContent=error.message;
    $('goal-error').hidden=false;
  } finally {
    polling=false;
    if (requestedRun!==selectedRun) poll();
  }
}

function stopReplay() {
  clearInterval(replayTimer);
  replayTimer=null;
  replay=null;
  replayPaused=false;
}

function beginReplay() {
  if (!latest?.events?.length) return;
  stopReplay();
  replay={data:JSON.parse(JSON.stringify(latest)),cursor:0};
  replayPaused=false;
  render();
  replayTimer=setInterval(()=>{
    if (!replay||replayPaused) return;
    if (replay.cursor<replay.data.events.length) replay.cursor+=1;
    render();
    if (replay.cursor>=replay.data.events.length) {
      clearInterval(replayTimer);
      replayTimer=null;
    }
  },1400);
}

$('goal-form').onsubmit=async event=>{
  event.preventDefault();
  const goal=$('goal').value.trim();
  if (!goal||activeState==='running'||activeState==='unknown'||submitting) return;
  if (!token) return $('auth-dialog').showModal();
  stopReplay();
  submitting=true;
  $('goal-error').hidden=true;
  render();
  try {
    await api('/api/research-demo',{method:'POST',body:JSON.stringify({goal})});
    selectedRun='';
    activeState='running';
    $('run-history').value='';
    const fragment=new URLSearchParams(location.hash.slice(1));
    fragment.delete('run');
    history.replaceState(null,'',location.pathname+'#'+fragment.toString());
    await poll();
  } catch(error) {
    $('goal-error').textContent=error.message;
    $('goal-error').hidden=false;
  } finally {submitting=false;render();}
};
$('run-history').onchange=async()=>{
  stopReplay();
  selectedRun=$('run-history').value;
  const fragment=new URLSearchParams(location.hash.slice(1));
  if (selectedRun) fragment.set('run',selectedRun); else fragment.delete('run');
  history.replaceState(null,'',location.pathname+'#'+fragment.toString());
  latest={state:'idle',project:'',elapsed:0,events:[],files:[],results:null,findings:'',_runId:selectedRun};
  render();
  $('status').querySelector('span').textContent='正在读取所选运行…';
  await poll();
};
$('files').onchange=loadFile;
$('timeline').onclick=event=>{
  const link=event.target.closest('[data-artifact]');
  if (!link) return;
  event.preventDefault();
  const name=link.dataset.artifact;
  if ([...$('files').options].some(option=>option.value===name)) {
    $('files').value=name;
    loadFile();
  }
};
$('replay').onclick=beginReplay;
$('pause').onclick=()=>{if(!replay)return;replayPaused=!replayPaused;render();};
$('live').onclick=()=>{stopReplay();render();};
$('auth-form').onsubmit=async event=>{
  event.preventDefault();
  rememberToken($('token').value);
  try {
    await api('/api/research-demo');
    $('auth-dialog').close();
    $('token').value='';
    await poll();
  } catch(error) {
    $('auth-error').textContent=error.message;
    $('auth-error').hidden=false;
  }
};
rememberToken(token);
if (token) poll(); else $('auth-dialog').showModal();
setInterval(poll,2000);
