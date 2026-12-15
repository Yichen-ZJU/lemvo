(() => {
'use strict';
const q = s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
const D=window.RESEARCH_DATA, repo=D.repository, base=repo+'/blob/main/', tree=repo+'/tree/main/';
const languages = {en:'English',zh:'简体中文',ja:'日本語',ko:'한국어'};
const requested = new URLSearchParams(location.search).get('lang');
const lang = Object.hasOwn(languages, requested) ? requested : 'en';
const t=window['LEMVO_'+lang.toUpperCase()];
const html=document.documentElement;
html.lang=lang==='zh'?'zh-CN':lang;
document.title=t.title;
q('meta[name="description"]').content=t.desc;
const manual=base+'README'+({en:'',zh:'.zh-CN',ja:'.ja',ko:'.ko'})[lang]+'.md';
const icons={
 arrow:'<path d="M3 12h17m-7-7 7 7-7 7"/>',
 up:'<path d="M12 21V3M5 10l7-7 7 7"/>',
 out:'<path d="M5 19 19 5M6 5h13v13"/>',
 chevron:'<path d="m5 9 7 7 7-7"/>',
 play:'<path d="m7 4 13 8L7 20Z" fill="currentColor" stroke-width="1.3"/>',
 pause:'<path d="M8 5v14m8-14v14" stroke-width="3.6"/>',
 globe:'<circle cx="12" cy="12" r="9.6"/><ellipse cx="12" cy="12" rx="4" ry="9.6"/><path d="M2.4 12h19.2"/>',
 menu:'<path d="M3 8h18M3 16h18"/>',
 search:'<circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>',
 close:'<path d="m6 6 12 12M18 6 6 18"/>',
 copy:'<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 5V4q0-1-1-1H5q-2 0-2 2v10q0 1 1 1h1"/>',
 check:'<path d="m3 12 6 6L21 6"/>', restart:'<path d="M4 11a8.5 8.5 0 1 1 1 6M4 4v7h7"/>',
 terminal:'<path d="m4 6 6 6-6 6M12 18h8"/>',
 github:'<path stroke="none" fill="currentColor" d="M12 .7A11.6 11.6 0 0 0 8.33 23.3c.58.11.8-.25.8-.56v-2.17c-3.25.71-3.94-1.39-3.94-1.39-.52-1.34-1.28-1.7-1.28-1.7-1.06-.72.08-.71.08-.71 1.17.08 1.79 1.2 1.79 1.2 1.04 1.78 2.73 1.27 3.4.98.1-.75.4-1.27.74-1.56-2.6-.3-5.32-1.3-5.32-5.8 0-1.28.45-2.33 1.2-3.15-.12-.29-.52-1.49.12-3.1 0 0 .99-.31 3.22 1.2a11.3 11.3 0 0 1 5.87 0c2.23-1.51 3.21-1.2 3.21-1.2.64 1.61.24 2.81.12 3.1.75.82 1.2 1.87 1.2 3.15 0 4.51-2.73 5.5-5.34 5.79.42.36.79 1.08.79 2.18v3.18c0 .31.21.67.8.56A11.6 11.6 0 0 0 12 .7Z"/>'
};
const ico=(name,w=18)=>`<svg width="${w}" height="${w}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${icons[name]}</svg>`;
const ext=(url,text,cl='text-link')=>`<a class="${cl}" href="${url}" target="_blank" rel="noopener noreferrer">${text} ${ico('out',15)}</a>`;
const brand=`<a href="#main" class="brand"><img src="assets/logo.png" width="40" height="40" alt="">Lemvo<span>.</span></a>`;
const kicker=(num,txt)=>`<div class="section-label"><span>${num} /</span> ${txt}</div>`;
const ids=['workflow','walkthrough','continuity','start'];
const engines=['Orchestrator','Lemvo Lens','Lemvo Peers'];
const anchors=['orchestrator','lens','peers'];
const files=['SKILL.md','templates/lemvo-lens.py','templates/lemvo-peers.py'];
// Three engravings share the palette and line weights of the moving cover.
function seal(k){
 let lines='';
 for(let i=0;i<13;i++){
  const a=i/12;
  if(k===0) lines+='<ellipse cx="32" cy="32" rx="14" ry="28" transform="rotate('+i*13.846+' 32 32)"/>';
  if(k===1) lines+='<ellipse cx="'+(23+18*a)+'" cy="32" rx="17" ry="26" transform="rotate(33 32 32)"/>';
  if(k===2) lines+='<path d="M5 '+(17+29*a)+'l27 -12 27 12-27 12Z"/>';
 }
 return '<svg class="seal" viewBox="0 0 64 64" stroke-width="1.05" stroke="currentColor" fill="none" aria-hidden="true">'+lines+'</svg>';
}
const engineSwitch=(name)=>`<div class="switch" role="group" aria-label="${t.change}">${['claude','codex'].map((v,i)=>`<button id="${name}-${v}" data-engine="${v}" aria-pressed="${!i}">${i?'Codex CLI':'Claude Code'}</button>`).join('')}</div>`;
const codeblock=id=>`<div class="codeblock"><div class="codebar"><span>${ico('terminal',16)} Bash</span><button data-copy="${id}">${ico('copy',15)} ${t.copy}</button></div><pre><code id="${id}"></code></pre></div>`;
const license=[['autoresearch','karpathy/autoresearch'],['Feynman','Companion-Inc/feynman'],['AI Research Skills','Orchestra-Research/AI-Research-SKILLs'],['InsightPro','Einsia/InsightPro'],['P-Accept','mikutyan4/P-Accept']];
q('#app').innerHTML=`
<a class="skip" href="#main">${t.skip}</a>
<header id="header"><div class="wrap head">
${brand}
<nav id="nav">${ids.map((id,i)=>`<a href="#${id}">${t.nav[i]}</a>`).join('')}</nav>
<div class="actions">
  <details class="languages"><summary aria-label="${t.lang}">${ico('globe',18)}<span>${languages[lang]}</span>${ico('chevron',14)}</summary><div>${Object.entries(languages).map(([k,v])=>`<a href="?lang=${k}" data-lang="${k}" lang="${k}" ${lang===k?'aria-current="true"':''}>${v}${lang===k?ico('check',14):''}</a>`).join('')}</div></details>
  ${ext(repo,ico('github',18)+' GitHub','btn dark gh')}
  <button id="menu" aria-label="${t.menu}" aria-controls="nav" aria-expanded="false">${ico('menu',22)}</button>
</div>
</div></header>
<main id="main">
<section class="hero wrap">
 <div class="intro">
   <div class="eyebrow"><a href="${base}CHANGELOG.md" target="_blank" rel="noopener"><i></i>v3.7.0</a><b></b>${t.eyebrow}</div>
   <h1>${t.line1}<br><em>${t.line2}</em></h1>
   <p>${t.sub}</p>
   <div class="ctas"><a class="btn primary" href="#start">${t.start} ${ico('arrow',20)}</a><a class="btn ghost" href="#walkthrough" id="replay">${ico('play',16)} ${t.watch}</a></div>
 </div>
 <figure class="plate">
   <svg class="form" viewBox="490 -3 722 505" role="img" aria-label="${t.figalt}">${window.lemvoWeave()}</svg>
   <svg viewBox="0 0 1000 700" class="orbits" aria-hidden="true">
    <path d="M157 104h90l55 92M850 578h-93l-62-95" fill="none" stroke="currentColor" stroke-width="1.2"/>
    <g fill="#f8f7f2" stroke-width="3"><circle cx="302" cy="196" r="6" stroke="#cd411c"/><circle cx="695" cy="483" r="6" stroke="#0e5852"/></g>
   </svg>
   <figcaption><a href="#orchestrator"><b>01</b> ${t.figure[0]}</a><a href="#orchestrator"><b>02</b> ${t.figure[1]}</a></figcaption>
   <button id="motion" aria-label="${t.motion[0]}">${ico('pause',14)}</button>
 </figure>
</section>
<section class="wrap engines" id="workflow" aria-label="${t.engineNav}">
 <div class="selector" role="group" aria-label="${t.engineNav}" id="capabilities">
  ${t.modules.map(([label],i)=>`<button data-module="${i}" aria-pressed="${!i}" aria-controls="instrument">
  ${seal(i)}<span><b>${engines[i]}</b><small>${label}</small></span>${ico('arrow',20)}</button>`).join('')}
 </div>
 <div class="split engine-detail" id="instrument" aria-live="polite"></div>
</section>
<section class="study" id="walkthrough">
 <div class="wrap section" id="demo-player">
  <div class="studynav">${kicker('02',t.section)}
   <div class="case-picker" role="group" aria-label="${t.pick}">
    <button data-study="post-training" aria-controls="study-intro study-panel">${t.postLabel}</button>
    <button data-study="visual-opd" aria-controls="study-intro study-panel">${t.opdLabel}</button>
   </div>
  </div>
  <div class="studyhead" id="study-intro" aria-live="polite"><h2></h2><p class="body"></p></div>
  <div class="lab">
   <div class="sequence" role="group" aria-label="${t.history}">${t.studySteps.map(([x],i)=>`<button data-phase="${i}" aria-controls="study-panel"><span>0${i+1}</span>${x}</button>`).join('')}</div>
   <div class="record" id="study-panel">
    <div class="record-copy">
     <div id="study-step" aria-live="polite"></div>
     <div class="controls"><button class="round" id="demo-toggle"></button><button id="demo-next"></button></div>
    </div>
    <div id="study-chart"></div>
   </div>
  </div>
  <div class="studyfoot">
   <span>${t.scope}</span>
   <details id="metrics"><summary>${t.notes} ${ico('chevron',16)}</summary></details>
  </div>
  <div id="data-detail" hidden></div>
 </div>
</section>
<section id="continuity" class="section wrap split continuity">
<div>${kicker('03',t.control)}<h2>${t.modeTitle}</h2><p class="body">${t.modeText}</p><div class="links">${ext(tree+'console/',t.console)} ${ext(tree+'desktop/',t.windows)}</div></div>
<div class="modes">${t.modes.map((x,i)=>`<div class="mode"><span class="modeFigure"></span><div><div class="mode-title"><h3>${x[0]}</h3><code>${i?'unattended':'guided'}</code></div><p>${x[1]}</p></div></div>`).join('')}</div>
</section>
<section class="setup" id="start"><div class="wrap section split"><div id="engines">${kicker('04',t.setup)}
 <h2>${t.setupTitle}</h2><p class="body">${t.setupText}</p>${ext(manual+'#quickstart',t.guide)}
 </div><div class="install">
 ${engineSwitch('install')}${codeblock('install-code')}
 <p>${t.say}</p><blockquote>${t.prompt}</blockquote>
 <details id="continuation-details"><summary>${t.long}<i></i></summary><p>${t.longText}</p>${codeblock('resident-code')}${ext(manual+'#run-modes',t.explain)}</details>
 <details id="mcp-details"><summary>${t.optional}<i></i></summary><p>${t.optionalText}</p>${ext(manual+'#research-tools',t.explain)}</details>
 </div></div>
</section>
<details id="skills" class="wrap library"><summary class="lib-toggle"><span>${t.library}</span>${ico("chevron",20)}</summary>
<div class="libtop"><div><p class="body">${t.skillsDesc}</p></div>${engineSwitch('library')}</div>
 <div class="filter"><label>${ico('search',21)}<input id="skill-search" type="search" aria-label="${t.search}" placeholder="${t.search}" autocomplete="off"></label>
 <label class="select"><select id="topic" aria-label="${t.all}"><option value="">${t.all}</option>${D.groups.map(g=>`<option value="${g.id}">${g[lang]} (${g.skills.length})</option>`).join('')}</select>${ico('chevron',17)}</label></div>
 <div class="numbers"><span id="skills-count" role="status"></span><a href="demo/release-snapshot.json" target="_blank">${t.source} ${ico('out',13)}</a></div>
 <div id="skill-grid"></div><button class="btn ghost" id="show-skills"></button>
</details>
</main>
<footer id="footer"><div class="wrap"><div class="end">${brand}<a class="top" href="#main">${t.top} ${ico('up',15)}</a></div>
 <div class="credit" id="evidence"><div id="acknowledgements"><small>${t.sourcelabel}</small> ${license.map(x=>ext('https://github.com/'+x[1],x[0],'source')).join(' ')}</div>
 ${ext('https://github.com/Yichen-ZJU','Yichen-ZJU')}</div></div></footer>`;

// Accessible navigation. Language links keep the current section.
const menu=q('#menu'), nav=q('#nav'), languagesMenu=q('.languages');
function openMenu(open){
 menu.setAttribute('aria-expanded',String(open)); nav.classList.toggle('visible',open);
 menu.innerHTML=ico(open?'close':'menu',22);
}
menu.onclick=()=>{languagesMenu.open=false;openMenu(menu.getAttribute('aria-expanded')==='false')};
languagesMenu.ontoggle=()=>{if(languagesMenu.open)openMenu(false)};
document.addEventListener('click',ev=>{
 if(!languagesMenu.contains(ev.target))languagesMenu.open=false;
 if(!ev.composedPath().includes(menu)&&nav.classList.contains('visible'))openMenu(false)
});
document.addEventListener('keydown',ev=>{
 if(ev.key==='Escape'){
   if(languagesMenu.open)q('.languages summary').focus();
   if(nav.classList.contains('visible'))menu.focus();
   languagesMenu.open=false;openMenu(false);
 }
});
function updateLinks(){
 all('[data-lang]').forEach(a=>{a.href='?lang='+a.dataset.lang+location.hash});
}
const paths=new Map([
 ['research-tools','lens'],['example','walkthrough'],['writing','orchestrator'],['run-modes','continuity'],
 ['install','start'],['direction-panel','orchestrator'],['writing-title','orchestrator'],['prepare','lens'],
 ['narrative-lenses-title','orchestrator'],['continuity-title','continuity'],['reflect','orchestrator'],
 ['optimize','orchestrator'],['write','orchestrator'],['demo-player','walkthrough']
]);
let activeModule=-1;
function instrument(index){
 if(activeModule===index)return;
 activeModule=index;
 const [,head,body,example,labels]=t.modules[index];
 all('[data-module]').forEach((b,i)=>b.setAttribute('aria-pressed',i===index));
 q('#instrument').innerHTML=`
  <div class="module-text">
    ${kicker('01',engines[index])}<h2>${head}</h2>
    <p class="body">${body}</p>
    <div class="links">${ext(base+'codex/skills/research-orchestrator/'+files[index],t.readSource)}<a class="text-link" href="#${index===2?'visual-opd':'post-training'}">${t.caseLink} ${ico('arrow',17)}</a></div>
  </div>
  <figure class="panel">
    <div class="fig-head"><span>${index===2?t.opdLabel:t.exampleLabel}</span><span aria-hidden="true">MLLM / 0${index+1}</span></div>
    <div class="sketch" aria-hidden="true">${drawing(index)}</div>
    <div class="legends">${labels.map(x=>`<span>${x}</span>`).join('')}</div>
    <figcaption>${example}</figcaption>
  </figure>`;
}
function drawing(index){
 const color='#126458',red='#d4421b';
 let svg='<svg viewBox="0 0 510 132" fill="none" stroke="'+color+'" stroke-width="1.1" stroke-linecap="round" stroke-linejoin="round">';
 function path(d,c=color,w=1.1){svg+='<path d="'+d+'" stroke="'+c+'" stroke-width="'+w+'"/>'}
 function ellipse(x,y,w,h,a=0,c=color){svg+='<ellipse cx="'+x+'" cy="'+y+'" rx="'+w+'" ry="'+h+'" transform="rotate('+a+' '+x+' '+y+')" stroke="'+c+'"/>'}
 function node(x,y,c=color){svg+='<circle cx="'+x+'" cy="'+y+'" r="5.5" fill="'+c+'" stroke="var(--paper)" stroke-width="2.5"/>'}
 for(const x of [123,293]){
   path('M'+x+' 66h93m-7 -4 7 4-7 4','#76928a',1.3);
 }
 for(let i=0;i<13;i++){
  const a=i/12;
  if(index===0){
   ellipse(85,66,10+a*26,36,-41+82*a);
   path('M205 66C229 '+(66-a*75)+' 238 '+(66-a*35)+' 255 66S291 '+(66+a*55)+' 305 66',red);
   path('M205 66C229 '+(66+a*46)+' 238 '+(66+a*39)+' 255 66S291 '+(66-a*33)+' 305 66');
   ellipse(425,66,13,40,i*13.85);
  }else if(index===1){
   path('M45 '+(43+i*4)+' Q73 '+(21+i*4)+' 85 '+(49+i*3)+' Q100 '+(23+i*4)+' 125 '+(43+i*4));
   ellipse(244+22*a,66,22,42,30,red);
   path('M387 '+(91-49*a)+'Q405 '+(44+a*17)+' 426 66T462 '+(37+62*a));
  }else{
   path('M45 '+(40+i*4)+'l40 -16 40 16-40 16Z');
   ellipse(255,66,38,8+29*a,0,red);
   path('M391 '+(32+i*5.5)+' l28 '+(9*a)+' 41 '+(-12*a));
  }
 }
 if(index===0){path('M425 109 Q425 125 410 125H99 Q85 125 85 109m-4 6 4 -6 4 6','#72988e');node(255,66,red)}
 if(index===1){path('M212 66h86M255 18v96',red);node(425,66,red)}
 if(index===2){path('M255 19v94',red);node(255,66,red);path('M404 103h58',red,2)}
 return svg+'</svg>';
}
function followAnchor(){
 updateLinks();
 const id=paths.get(location.hash.slice(1))||location.hash.slice(1);
 const i=anchors.indexOf(id);
 if(i>=0)instrument(i);
 const caseLink=id==='visual-opd'||id==='post-training';
 if(caseLink)chooseStudy(id);
 const target=document.getElementById(i>=0?'workflow':caseLink?'walkthrough':id);
 if(!target)return;
 if(target.tagName==='DETAILS')target.open=true;
 if(i>=0||caseLink||location.hash.slice(1)!==id)target.scrollIntoView();
}
all('[data-module]').forEach((b,i)=>b.onclick=()=>{
 instrument(i);
 history.replaceState(history.state,'','#'+anchors[i]);updateLinks();
 q('#workflow').scrollIntoView({block:'start'});
});
instrument(0);
window.addEventListener('hashchange',followAnchor);
all('.plate a').forEach(a=>a.onclick=()=>{if(a.hash===location.hash)followAnchor()});
all('.modeFigure').forEach((node,j)=>{
 let parts='';
 for(let k=0;k<16;k++)parts+=`<ellipse cx="${j?37:22+2*k}" cy="37" rx="17" ry="30" transform="rotate(${j?11.25*k:39} 37 37)"/>`;
 node.innerHTML=`<svg viewBox="-6 -6 86 86" stroke="currentColor" stroke-width="1.1" fill="none" aria-hidden="true">${parts}</svg>`;
});
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
let heroPlaying=!reduced.matches,shown=false;
const motion=q('#motion'),plate=q('.plate'),weave=q('svg.form');
function setMotion(){
 motion.innerHTML=ico(heroPlaying?'pause':'play',15);
 motion.setAttribute('aria-label',t.motion[heroPlaying?0:1]);
 if(heroPlaying&&shown&&!document.hidden)weave.unpauseAnimations();
 else weave.pauseAnimations();
}
new IntersectionObserver(([entry])=>{shown=entry.isIntersecting;setMotion()}).observe(plate);
reduced.addEventListener('change',()=>{heroPlaying=!reduced.matches;setMotion()});
document.addEventListener('visibilitychange',setMotion);
motion.onclick=()=>{heroPlaying=!heroPlaying;setMotion()};
setMotion();

// A visual counterfactual, drawn here rather than taken from a study dataset.
const graph=q('#study-chart'),playBtn=q('#demo-toggle'),nextBtn=q('#demo-next');
let step=0,timer,playing=false;
function apple(kind){
 const tint=kind==='green'?'#a4c963':'#ec5d36';
 const shape='M100 58 C52 30 17 76 42 133 C61 178 76 166 100 164 C124 166 139 178 158 133 C183 76 148 30 100 58Z';
 let ink='';
 for(let i=0;i<31;i++){
  const r=(i-15)/15,dx=r*75;
  ink+='<path d="M'+(100+r*22)+' 38 C'+(100+dx*1.4)+' 49 '+(100+dx*1.28)+' 150 '+(100+r*34)+' 180"/>';
 }
 for(let i=0;i<17;i++){
  const y=39+i*8;
  ink+='<path d="M20 '+y+' Q100 '+(y+36)+' 180 '+y+'"/>';
 }
 const leaf='<path d="M102 42Q115 15 143 24Q128 49 102 42Z" fill="#a7cb9e"/><path d="M103 42L137 26" stroke="#28644d"/>';
 const view=kind==='hidden'?
  '<rect x="30" y="35" width="140" height="125" rx="8" stroke="#9fb6a8" stroke-dasharray="5 6"/><path d="M60 131L138 55" stroke="#c2d7c9" stroke-width="2"/>':
  '<defs><clipPath id="cut-'+kind+'"><path d="'+shape+'"/></clipPath></defs>'+
  '<ellipse cx="100" cy="168" rx="57" ry="5" fill="#051c1a" opacity=".65"/>'+
  '<path d="'+shape+'" fill="'+tint+'"/><g clip-path="url(#cut-'+kind+')" stroke="#2b2c23" stroke-opacity=".54" stroke-width=".8">'+ink+'</g>'+
  '<path d="M100 65Q102 39 89 27" stroke="#edd9ab" stroke-width="4" stroke-linecap="round"/>'+leaf+
  '<path d="M61 68Q49 76 49 93" stroke="#fff4ce" stroke-width="4" stroke-linecap="round"/>';
 return '<svg viewBox="0 0 200 196" fill="none" aria-hidden="true"><path d="M15 33V15H33M167 15H185V33M15 163V181H33M167 181H185V163" stroke="#789b90"/>'+view+'</svg>';
}
function chart(){
 const kinds=[['red'],['red','red'],['hidden','hidden'],['red','green']][step];
 graph.innerHTML=`
  <div class="chartlabel">${t.measure[step]}</div>
  <div class="comparison" data-scene="${step}">
   ${kinds.map((kind,i)=>`<figure>${apple(kind).replaceAll('cut-'+kind,'cut-'+kind+i)}${step?'<figcaption>'+(step===3?t.parts:t.trainingPair)[i]+'</figcaption>':''}</figure>`).join('')}
  </div>
  <div class="question">${t.question}</div>`;
}
// Illustrative generation paths. Length and spacing carry no measured values.
function pathFigure(scene,row){
 const main='#a5d8c4',accent='#ff926b',axis='#62887e';
 const end=scene===0&&row===0?268:scene===0?222:268;
 let lines='';
 for(let i=-5;i<=5;i++){
  const amp=i*2.5;
  lines+='<path d="M12 24Q50 '+(24+amp*2.6)+' 88 24T164 24Q209 '+(24+amp*2)+' '+end+' 24" stroke="'+(row===0?accent:main)+'" stroke-width=".83"/>';
 }
 const close='<circle cx="'+end+'" cy="24" r="8" fill="#122d2b" stroke="'+main+'" stroke-width="2"/>';
 const limit='<path d="M268 3V45" stroke="'+accent+'" stroke-dasharray="4 3" stroke-width="2"/>';
 const next='<path d="M254 14L266 24L254 34M268 14L280 24L268 34" stroke="'+main+'" stroke-width="2"/>';
 const stop='<rect x="260" y="16" width="16" height="16" rx="2" fill="#133432" stroke="'+accent+'" stroke-width="2"/>';
 let mark;
 if(scene<2)mark=limit+(scene===0?(row?close:''):'<path d="M170 24h90" stroke="'+axis+'" stroke-dasharray="3 4"/>');
 else mark=row===0?stop:row===1?next:stop+'<path d="M280 14L292 24L280 34" stroke="'+main+'" stroke-width="2"/>';
 return '<svg viewBox="0 0 300 48" fill="none" aria-hidden="true">'+lines+'<circle cx="12" cy="24" r="4" fill="'+main+'"/>'+mark+'</svg>';
}
let studyId='';
function renderFigure(){
 if(studyId==='post-training'){chart();return}
 const d=t.opd;
 graph.innerHTML=`<div class="chartlabel">${d.measure[step]}</div>
  <div class="tracks">${d.diagrams[step].map((label,i)=>`<div><span>${label}</span>${pathFigure(step,i)}</div>`).join('')}</div>
  <div class="question">${d.captions[step]}</div>`;
}
const metrics=q('#metrics');
metrics.ontoggle=()=>{q('#data-detail').hidden=!metrics.open};
function stop(){
 clearTimeout(timer);playing=false;playBtn.innerHTML=ico('play',16);playBtn.setAttribute('aria-label',t.animation);
}
function chooseStudy(id){
 if(id===studyId)return;
 stop();studyId=id;
 const d=id==='post-training'?t:t.opd;
 all('[data-study]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.study===id));
 q('#study-intro h2').textContent=d.studyTitle;
 q('#study-intro p').textContent=d.studyDesc;
 q('.install blockquote').textContent=id==='post-training'?t.prompt:t.opdPrompt;
 all('[data-phase]').forEach((b,i)=>b.lastChild.textContent=d.studySteps[i][0]);
 q('.studyfoot>span').textContent=d.scope;
 metrics.open=false;
 q('#metrics summary').innerHTML=d.notes+ico('chevron',16);
 q('#data-detail').innerHTML=`<p>${d.dataNote}</p><p>${d.studyNote}</p>`;
 advance(0);
}
function advance(k){
 step=k;
 const d=studyId==='post-training'?t:t.opd;
 const [,title,body]=d.studySteps[k];
 all('[data-phase]').forEach((b,i)=>b.setAttribute('aria-pressed',i===k));
 const role=[1,2,0,0][k];
 q('#study-step').innerHTML=`<small>${k===3?t.proposal:t.history} · 0${k+1} / 04</small><h3>${title}</h3><p>${body}</p>
 <a class="byline" href="#${anchors[role]}">${seal(role)}<span><b>${engines[role]}</b> · ${t.by[k]}</span>${ico('arrow',15)}</a>`;
 nextBtn.innerHTML=k===3?t.restart+ico('restart',18):t.next+ico('arrow',18);
 renderFigure();
 if(step===3)stop();
}
function autoplay(){
 clearTimeout(timer);
 playing=true;playBtn.innerHTML=ico('pause',16);playBtn.setAttribute('aria-label',t.pauseCase);
 const tick=()=>{advance(step+1);if(playing)timer=setTimeout(tick,9000)};
 timer=setTimeout(tick,9000);
}
chooseStudy('post-training');
all('[data-study]').forEach(b=>b.onclick=()=>{
 chooseStudy(b.dataset.study);
 history.replaceState(history.state,'','#'+studyId);
 updateLinks();
});
playBtn.onclick=()=>{if(playing)stop();else{if(step===3)advance(0);autoplay()}};
q('#replay').onclick=()=>{stop();advance(0);if(!reduced.matches)autoplay()};
nextBtn.onclick=()=>{stop();advance((step+1)%4)};
all('[data-phase]').forEach(b=>b.onclick=()=>{stop();advance(+b.dataset.phase)});
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});
new IntersectionObserver(([entry])=>{if(!entry.isIntersecting&&playing)stop()}).observe(q('.lab'));
// The two engine selectors share one preference. Each skill links to its own tree.
let engine='claude',expanded=false;
const grid=q('#skill-grid'),search=q('#skill-search'),topic=q('#topic'),more=q('#show-skills');
const extraNames={'research-orchestrator':'Lemvo Lens Lemvo Peers 文献检索 同行参照 论文检索 文献検索 연구 검색', 'paper-production':'Lemvo Peers 同行评审','autoresearch':'自动实验 内循环','experiment-forge':'实验包','paper-narrative':'论文写作'};
const list=D.groups.flatMap(g=>g.skills.map(s=>({name:s.name,label:g[lang],group:g.id,index:[s.name,g.en,g[lang],extraNames[s.name]||""].join(' ').toLowerCase().replaceAll('-',' ')})));
function filter(){
 const query=search.value.toLowerCase().trim().replaceAll('-',' ').split(/\s+/);
 const items=list.filter(s=>(!topic.value||s.group===topic.value)&&query.every(word=>s.index.includes(word)));
 const limit=expanded?items.length:9;
 grid.innerHTML=items.length?items.slice(0,limit).map(s=>`<a href="${base}${engine}/skills/${s.name}/SKILL.md" target="_blank" rel="noopener"><span>${s.label}</span><strong>${s.name}</strong>${ico('out',16)}</a>`).join(''):`<p class="empty">${t.none}</p>`;
 q('#skills-count').textContent=items.length+' / '+D.sharedCount+' '+t.match;
 more.hidden=items.length<=9;more.innerHTML=expanded?t.less+ico('up',16):t.show+' ('+items.length+') '+ico('chevron',16);
}
function choose(cli){
 engine=cli;all('[data-engine]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.engine===engine));
 q('#install-code').textContent=`git clone ${repo}.git\ncd lemvo/${cli}\nbash ${cli==='claude'?'install.sh':'setup.sh install'}`;
 q('#resident-code').textContent=`RUN="$HOME/.${cli}/skills/research-orchestrator/templates/lemvo-run.sh"\nbash "$RUN" supervise "$PWD" --engine ${cli} --mode unattended`;
 filter();
}
all('[data-engine]').forEach(b=>b.onclick=()=>choose(b.dataset.engine));
more.onclick=()=>{expanded=!expanded;filter();if(!expanded)q('#skills').scrollIntoView()};
search.oninput=topic.onchange=()=>{expanded=false;filter()};
choose('claude');
all('button[data-copy]').forEach(button=>button.onclick=async()=>{
 const code=document.getElementById(button.dataset.copy);
 let ok=false;
 try{await navigator.clipboard.writeText(code.textContent);ok=true}catch{
   const range=document.createRange();range.selectNodeContents(code);const sel=getSelection();sel.removeAllRanges();sel.addRange(range);
   try{ok=document.execCommand('copy')}catch{}
   if(ok)sel.removeAllRanges();
 }
 button.innerHTML=ok?ico('check',15)+t.copied:t.copyFail;
 clearTimeout(button.restore);
 button.restore=setTimeout(()=>button.innerHTML=ico('copy',15)+' '+t.copy,2000);
});
followAnchor();
html.classList.remove('loading');
})();
