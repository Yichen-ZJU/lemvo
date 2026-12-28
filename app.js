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
q('meta[property="og:description"]').content=t.desc;
q('meta[property="og:title"]').content=t.title;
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
const ids=['workflow','literature','walkthrough','continuity','writing','start'];
const skill=name=>base+'codex/skills/'+name+'/SKILL.md';
const ref=name=>base+'codex/skills/research-orchestrator/references/'+name+'.md';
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
const credits=[['Academic Research Skills','Imbad0202/academic-research-skills'],['autoresearch','karpathy/autoresearch'],['Feynman','Companion-Inc/feynman'],['AI Research Skills','Orchestra-Research/AI-Research-SKILLs'],['InsightPro','Einsia/InsightPro'],['P-Accept','mikutyan4/P-Accept']];
// Small engraved diagrams use the same line and color language as the cover.
function orb(n){
 const strokes=Array.from({length:17},(_,i)=>n?
 `<ellipse cx="${36+i*1.7}" cy="46" rx="21" ry="33" transform="rotate(-38 50 46)"/>`:
 `<ellipse cx="48" cy="48" rx="17" ry="36" transform="rotate(${i*10.59} 48 48)"/>`).join('');
 return `<svg aria-hidden="true" viewBox="0 0 96 96" stroke="currentColor" fill="none">${strokes}</svg>`;
}
function motif(n){
 let lines='';
 for(let i=0;i<13;i++){
  lines+=n?`<path d="M5 ${18+i*2.2}C19 ${-7+i*4} 42 ${70-i*4} 60 ${14+i*2.2}"/>`:`<path d="M${7+i*3.25} 50l10 -36"/>`;
 }
 return `<svg aria-hidden="true" viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="1.2">${lines}</svg>`;
}
function trajectory(){
 let lines='';
 for(let i=0;i<=14;i++){
  const a=i/14;
  lines+=`<path d="M60 57C102 ${57-a*73} 139 ${57-a*42} 180 57S260 ${57+a*62} 300 57S380 ${57-a*66} 420 57" stroke="${i<7?'#d4421b':'#13685b'}"/>`;
 }
 return `<svg aria-hidden="true" viewBox="0 0 480 124" fill="none" stroke-width="1.15" stroke-linecap="round">
   <path d="M60 57H420M420 64V89Q420 110 397 110H83Q60 110 60 89V72m-5 6 5-6 5 6" stroke="#849b91" stroke-dasharray="3 4"/>
   ${lines}
   ${[60,180,300,420].map((x,i)=>`<circle cx="${x}" cy="57" r="8" fill="${i===1?'#d4421b':'#13685b'}" stroke="#fafaf2" stroke-width="3"/>`).join('')}
 </svg>`;
}
function pulse(i){
 let paths='';
 for(let j=-6;j<=6;j++){
  const h=j*(i===1?.31:3.7);
  paths+=`<path d="M0 39H14Q42 ${39+h*2} 70 39T126 39T182 39H220" />`;
 }
 return `<svg aria-hidden="true" viewBox="0 0 220 78" fill="none" stroke="currentColor" stroke-width=".9">
 ${paths}<circle r="5.7" cx="14" cy="39" stroke="var(--paper)" stroke-width="2" fill="currentColor"/></svg>`;
}
function paperArtwork(){
 const textLines=(x,y,w,n)=>Array.from({length:n},(_,i)=>`<rect x="${x}" y="${y+i*10}" width="${w*(i===n-1?.63:i%4===2?.9:1)}" height="2.8" rx="1.4" fill="#73877e" opacity=".49"/>`).join('');
 let mesh='';
 for(let j=0;j<23;j++){
  const a=j/22;
  mesh+=`<path d="M98 ${298-a*37} C133 ${322-a*30} 182 ${160+a*120} 216 255 S284 ${229+a*143} 324 ${217+a*9}" fill="none" stroke="${j<10?'#cd461e':'#13685b'}" stroke-width="1.15"/>`;
 }
 return `<figure>
  <svg viewBox="0 0 560 510" aria-hidden="true" fill="none">
    <g stroke="#8faba0" stroke-width="1.2"><rect x="42" y="74" width="302" height="380" fill="#d6dfd4" transform="rotate(-9 193 264)"/><rect x="56" y="58" width="302" height="391" fill="#edf0e5" transform="rotate(-4 207 254)"/><rect x="72" y="43" width="292" height="393" fill="#fffef7"/></g>
    <path d="M96 71h243M96 403h243" stroke="#89a097"/>
    <rect x="97" y="91" width="198" height="10" fill="#193c36"/><rect x="97" y="110" width="136" height="10" fill="#193c36"/>
    <rect x="97" y="135" width="50" height="4" fill="#d4421b"/>${textLines(97,156,231,4)}
    <path d="M97 206v107h231" stroke="#8da398"/>${mesh}
    ${textLines(97,332,111,6)}${textLines(226,332,104,6)}
    <path d="M180 409h54" stroke="#d4421b" stroke-width="3"/>
    ${[[302,96],[324,219],[315,363]].map(([x,y],i)=>`<g stroke="${i===1?'#cd461e':'#13685b'}" fill="none"><path d="M${x} ${y}H400l12 -12h117"/><circle cx="${x}" cy="${y}" r="5" fill="var(--paper)" stroke-width="2.5"/></g>`).join('')}
  </svg>
  ${t.paperLabels.map((label,i)=>`<span class="sheet-label sheet-${i}">${label}</span>`).join('')}
 </figure>`;
}
function fan(){
 let strokes='';
 for(let i=0;i<4;i++){
   const y=36+i*100;
   for(let j=0;j<8;j++){
     const k=j*3;
     strokes+=`<path d="M9 186C${90-k} ${186+2*k-20} ${56-k} ${y+2*k-20} 147 ${y}" stroke="${i%2===1?'#13685b':'#d4421b'}"/>`;
   }
   strokes+=`<circle cx="147" cy="${y}" r="5" stroke="var(--paper)" stroke-width="1.8" fill="${i%2===1?'#13685b':'#d4421b'}"/>`;
 }
 return `<svg viewBox="0 0 158 372" preserveAspectRatio="none" aria-hidden="true" fill="none" stroke-width="1">${strokes}<circle cx="9" cy="186" r="6" fill="var(--ink)" stroke="var(--paper)" stroke-width="2"/></svg>`;
}
const [mapLabel,mapTitle,mapHint,nextRole,...roles]=t.researchMap;
const roleNames=['Orchestrator','Lens Discovery','Lens Evolution','Peers','Supervisor','Controller'];
function researchMap(){
 const points=[[50,50],[80,10],[20,10],[83,90],[50,90],[17,90]];
 return `<div class="research-map" id="architecture">
 <div class="map-head"><div class="micro">${mapLabel}</div><h3>${mapTitle}</h3><p>${mapHint}</p></div>
 <div class="map-plot" role="group" aria-label="${mapLabel}">
 <svg viewBox="0 0 600 400" preserveAspectRatio="none" aria-hidden="true">
 <path class="map-guides" d="M120 40V300L102 360M480 40V300L498 360M300 200V360"/>
 <g class="map-track"><path d="M300 200C210 200 220 100 120 100A100 100 0 0 0 120 300C220 300 210 200 300 200"/>
 <path d="M300 200C390 200 380 100 480 100A100 100 0 0 1 480 300C380 300 390 200 300 200"/></g>
 <path fill="var(--red)" stroke="none" d="M11 193L20 210L29 193Z"/>
 <path fill="var(--green)" stroke="none" d="M571 193L580 210L589 193Z"/>
 </svg>
 ${t.loopSteps.map((s,i)=>`<div class="map-loop loop-${i}"><b>${t.figure[i]}</b><span>${s}</span></div>`).join('')}
 ${points.map(([x,y],i)=>`<button style="left:${x}%;top:${y}%" data-role-index="${i}" aria-controls="map-note"><b>${roleNames[i]}</b><span>${roles[i][0]}</span></button>`).join('')}
 </div>
 <div class="map-detail"><div id="map-note" aria-live="polite" aria-atomic="true"></div>
 <button class="text-link" id="next-role">${nextRole} ${ico('arrow',16)}</button></div></div>`;
}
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
   <div class="eyebrow"><a class="evolution-link" href="#evolution"><i></i>${t.lab.link} ${ico("arrow",14)}</a><b></b>${t.eyebrow}</div>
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
   <figcaption><a href="#optimize"><b>01</b> ${t.figure[0]}</a><a href="#reflect"><b>02</b> ${t.figure[1]}</a></figcaption>
   <button id="motion" aria-label="${t.motion[0]}">${ico('pause',14)}</button>
 </figure>
</section>
<div class="wrap selector" id="capabilities">
 ${engines.map((name,i)=>`<a data-module="${i}" href="#${anchors[i]}">${seal(i)}<span><b>${name}</b><small>${t.strap[i]}</small></span>${ico('arrow',20)}</a>`).join('')}
</div>
<section id="evolution" aria-labelledby="lab-title"></section>
<section class="wrap feature" id="workflow">
 <div class="split decision" id="orchestrator">
  <div>${kicker('01','Orchestrator')}
   <h2>${t.overview}</h2><p class="body">${t.lead}</p>
   <div class="links">${ext(skill('research-orchestrator'),t.protocol)}<a class="text-link" href="#architecture">${mapLabel} ${ico("arrow",16)}</a><a class="text-link" href="#routes">${t.nextRoute} ${ico('arrow',16)}</a></div>
  </div>
  <div class="two-loops">
   ${t.loops.map(([label,question,body],i)=>`<article id="${i?'reflect':'optimize'}">${orb(i)}
     <div><div class="micro">${label}</div><h3>${question}</h3><p>${body}</p></div></article>`).join('')}
  </div>
 </div>
 ${researchMap()}
 <div class="entry" id="routes">
  <div class="entry-top"><h3>${t.routeTitle}</h3>
   <div class="entry-tabs" role="group" aria-label="${t.routeTitle}">${t.routes.map(([label],i)=>`<button aria-controls="route-output" data-route="${i}">${label}</button>`).join('')}</div>
  </div>
  <div id="route-output" aria-live="polite"></div>
 </div>
</section>
<section id="literature" class="tinted">
 <div class="wrap feature">
  <div class="section-intro">${kicker('02',t.literature)}<h2>${t.litTitle}</h2><p class="body">${t.litLead}</p></div>
  <div class="duet">
   ${t.tools.map(([tag,body,labels],i)=>`<article id="${anchors[i+1]}">
    <a class="tool-name" href="${base+'codex/skills/research-orchestrator/'+files[i+1]}" target="_blank" rel="noopener noreferrer"><span>${engines[i+1]}</span>${ico('out',19)}</a>
    <div class="sketch" aria-hidden="true">${drawing(i+1)}</div>
    <div class="legends">${labels.map(x=>`<span>${x}</span>`).join('')}</div>
    <h3>${tag}</h3><p>${body}</p>
   </article>`).join('')}
  </div>
  <aside class="method-note">${seal(0)}<div><h3>${t.extra[0]}</h3><p>${t.extra[1]}</p></div>
   ${ext(base+'codex/skills/shared-references/paper-to-method.md',t.method)}</aside>
 </div>
</section>
<section class="wrap feature" id="experiments">
 <div class="split labpack">
  <div>${kicker('03',t.experiment)}
   <h2>${t.experimentTitle}</h2><p class="body">${t.experimentLead}</p>
   <div class="mini-feature">${ext(skill('experiment-forge'),'Experiment Forge')}<p>${t.forge}</p></div>
   <div class="mini-feature">${ext(skill('autoresearch'),'Autoresearch')}<p>${t.auto}</p></div>
  </div>
  <figure class="bundle">
   <figcaption class="fig-head"><strong>${t.notebook}</strong><span>Experiment Forge</span></figcaption>
   <div class="bundle-trace">${trajectory()}<div>${t.art.map(n=>`<span>${n}</span>`).join('')}</div></div>
   ${t.files.map(([label,desc],i)=>`<div class="bundle-file"><div><code>${['prepare.py','train.py','program.md','results.tsv'][i]}</code><small>${t.fileTags[i]}</small></div><p><b>${label}</b> · ${desc}</p></div>`).join('')}
  </figure>
 </div>
 <div class="checks">${t.checks.map(([title,body],i)=>`<article>${motif(i)}<div><h3>${title}</h3><p>${body}</p></div></article>`).join('')}</div>
 <div class="fork" id="decisions">
  <div><div class="micro">${t.forkLabel}</div><h2>${t.forkTitle}</h2><p class="body">${t.forkIntro}</p></div>
  ${fan()}
  <div class="outcomes">${t.forks.map(([label,desc])=>`<article><h3>${label}</h3><p>${desc}</p></article>`).join('')}</div>
 </div>
</section>
<section class="study" id="walkthrough">
 <div class="wrap section" id="demo-player">
  <div class="studynav">${kicker('04',t.section)}
   <div class="case-picker" role="group" aria-label="${t.pick}">
    <button data-study="post-training" aria-controls="study-intro study-panel">${t.postLabel}</button>
    <button data-study="visual-opd" aria-controls="study-intro study-panel">${t.opdLabel}</button>
   </div>
  </div>
  <div class="studyhead" id="study-intro" aria-live="polite"><h2></h2><p class="body"></p></div>
  <div class="lab">
   <div class="sequence" role="group" aria-label="${t.history}">${t.studySteps.map(([x],i)=>`<button data-phase="${i}" aria-controls="study-panel"><span>0${i+1}</span>${x}</button>`).join('')}</div>
       <div class="case-outcomes" id="case-outcomes" role="group" aria-labelledby="case-caption">
     <span id="case-caption"></span>
     ${t.outcomes.map((_,i)=>`<button data-result="${i}" aria-controls="study-panel"><b>${'ABC'[i]}</b><span></span></button>`).join('')}
    </div>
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
<section class="feature wrap" id="continuity">
 <div class="section-intro">${kicker('05',t.continuity)}
  <h2>${t.continueTitle}</h2><p class="body">${t.continueLead}</p>
 </div>
 <ol class="events">
  ${t.events.map(([title,desc],i)=>`<li>${pulse(i)}<h3>${title}</h3><p>${desc}</p></li>`).join('')}
 </ol>
 <article id="supervisor" aria-labelledby="patrol-title">
  <div class="micro">${t.patrol.label}</div>
  <h3 id="patrol-title">${t.patrol.title}</h3>
  <p>${t.patrol.lead}</p>
  <div class="patrol-switch" role="group" aria-labelledby="patrol-title">
   ${t.patrol.examples.map(([name],i)=>`<button data-patrol="${i}" aria-pressed="${i===0}" aria-controls="patrol-story">${name}</button>`).join('')}
  </div>
  <ol id="patrol-story" aria-live="polite" aria-atomic="true"></ol>
 </article>
 <div class="project-log">
  <h3>${t.memoryTitle}</h3>
  <div>${t.memory.map((desc,i)=>`<p><code>${['research-state.yaml','findings.md','logs/experiments.jsonl'][i]}</code><span>${desc}</span></p>`).join('')}</div>
  <div class="refs">${ext(ref('work-units'),t.handoff)}${ext(ref('runtime-recovery'),t.recovery)}</div>
 </div>
 <div class="split controls-grid" id="run-modes">
  <div><h2>${t.modeTitle}</h2><p class="body">${t.modeText}</p><div class="links">${ext(tree+'console/',t.console)} ${ext(tree+'desktop/',t.windows)}</div></div>
  <div class="modes">${t.modes.map((x,i)=>`<div class="mode"><span class="modeFigure"></span><div><div class="mode-title"><h3>${x[0]}</h3><code>${i?'unattended':'guided'}</code></div><p>${x[1]}</p></div></div>`).join('')}</div>
 </div>
</section>
<section id="writing" class="manuscript">
 <div class="wrap feature split">
  <div class="paper-art">${paperArtwork()}</div>
  <div>${kicker('06',t.writing)}
   <h2>${t.writingTitle}</h2><p class="body">${t.writingLead}</p>
   <div class="paper-path">${t.paper.map(([head,desc],i)=>`<article><span aria-hidden="true">0${i+1}</span><div><h3>${head}</h3><p>${desc}</p></div></article>`).join('')}</div>
   <div class="links">${t.paperLinks.map((label,i)=>ext(skill(['paper-story','paper-production','pre-submission-reviewer'][i]),label)).join('')}</div>
  </div>
 </div>
</section>
<section class="setup" id="start"><div class="wrap section split"><div id="engines">${kicker('07',t.setup)}
 <h2>${t.setupTitle}</h2><p class="body">${t.setupText}</p><div class="links">${ext(manual+'#quickstart',t.guide)}${ext(base+'docs/USAGE'+(lang==='zh'?'.zh-CN':'')+'.md',t.shell)}</div>
 ${t.tutorials ? `<nav class="tutorials" aria-label="${t.shell}">${t.tutorials.map(([name,id])=>ext(base+'docs/USAGE.zh-CN.md#'+id,name)).join('')}</nav>` : ''}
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
 <div class="credit" id="evidence"><div id="acknowledgements"><small>${t.sourcelabel}</small><div class="credit-list">${credits.map(x=>ext('https://github.com/'+x[1],x[0],'source')).join(' ')}</div>
  ${t.licenseNote ? `<div class="license-note">${t.licenseNote} Cheng-I Wu 的 ${ext(base+'codex/skills/academic-research-suite/ars/LICENSE','Academic Research Skills')} 采用 CC BY-NC 4.0，限非商业使用。 ${ext(manual+'#license',t.licenseLink)}</div>` : ''}</div>
 ${ext('https://github.com/Yichen-ZJU','Yichen-ZJU')}</div></div></footer>`;

window.LemvoMethodLab(q('#evolution'),t.lab,ref('lens-experience'));
const patrolButtons=all('[data-patrol]');
function showPatrol(index){
 q('#patrol-title').textContent=index===0?t.patrol.title:t.patrol.batchTitle;
 patrolButtons.forEach((el,i)=>el.setAttribute('aria-pressed',String(i===index)));
 q('#patrol-story').innerHTML=t.patrol.roles.map((role,i)=>
  `<li><span class="patrol-mark" aria-hidden="true">0${i+1}</span><h4>${role}</h4><p>${t.patrol.examples[index][i+1]}</p></li>`).join('');
}
patrolButtons.forEach((el,i)=>el.onclick=()=>showPatrol(i));
showPatrol(0);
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
function selectRole(index){
 all('[data-role-index]').forEach((el,i)=>el.setAttribute('aria-pressed',String(index===i)));
 q('.map-plot').dataset.selected=index;
 q('#map-note').innerHTML=`<div class="micro">0${index+1} / 06　 ${roleNames[index]}</div><h4>${roles[index][1]}</h4><p>${roles[index][2]}</p>${index===4?`<a class="text-link" href="#supervisor">${t.patrol.label} ${ico("arrow",16)}</a>`:""}`;
 q('#next-role').onclick=()=>selectRole((index+1)%roles.length);
}
all('[data-role-index]').forEach((el,i)=>el.onclick=()=>selectRole(i));
selectRole(0);
function selectRoute(index){
 const [,title,body,output]=t.routes[index];
 all('[data-route]').forEach((button,i)=>button.setAttribute('aria-pressed',String(i===index)));
 q('#route-output').innerHTML=`<div><h3>${title}</h3><p>${body}</p></div>
 <div class="route-receipt"><span class="micro">${t.delivers}</span><strong>${output}</strong></div>`;
}
all('[data-route]').forEach((button,i)=>button.onclick=()=>selectRoute(i));
selectRoute(0);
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
  if(index===1){
   path('M45 '+(43+i*4)+' Q73 '+(21+i*4)+' 85 '+(49+i*3)+' Q100 '+(23+i*4)+' 125 '+(43+i*4));
   ellipse(244+22*a,66,22,42,30,red);
   path('M387 '+(91-49*a)+'Q405 '+(44+a*17)+' 426 66T462 '+(37+62*a));
  }else{
   path('M45 '+(40+i*4)+'l40 -16 40 16-40 16Z');
   ellipse(255,66,38,8+29*a,0,red);
   path('M391 '+(32+i*5.5)+' l28 '+(9*a)+' 41 '+(-12*a));
  }
 }

 if(index===1){path('M212 66h86M255 18v96',red);node(425,66,red)}
 if(index===2){path('M255 19v94',red);node(255,66,red);path('M404 103h58',red,2)}
 return svg+'</svg>';
}
const paths=new Map([
 ['release','evolution'],
 ['research-tools','literature'],['example','walkthrough'],['install','start'],['direction-panel','orchestrator'],
 ['writing-title','writing'],['prepare','lens'],['narrative-lenses-title','writing'],['continuity-title','continuity'],
 ['write','writing'],['demo-player','walkthrough'],['instrument','orchestrator'],['forge','experiments']
]);
function followAnchor(){
 updateLinks();
 const hash=location.hash.slice(1);
 const id=paths.get(hash)||hash;
 const caseLink=id==='visual-opd'||id==='post-training';
 if(caseLink)chooseStudy(id);
 const target=document.getElementById(caseLink?'walkthrough':id);
 if(!target)return;
 if(target.tagName==='DETAILS')target.open=true;
 if(caseLink||hash!==id)target.scrollIntoView();
}
window.addEventListener('hashchange',followAnchor);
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
// Illustrative generation paths. Length and spacing carry no measured values.
function pathFigure(scene,row){
 const main='#a5d8c4',accent='#ff926b';
 const end=scene===0&&row===0?268:scene===0?222:268;
 if(scene===1){
  const dot=(x,y,c)=>'<circle cx="'+x+'" cy="'+y+'" r="6" fill="#133432" stroke="'+c+'" stroke-width="2"/>';
  let art=dot(12,12,accent)+dot(12,36,main);
  for(const side of [-1,1]){
   const y=24+side*12,c=side<0?accent:main;
   const path=row===0?'M18 '+y+'H260':row===1?'M18 '+y+'C116 '+y+' 152 '+(48-y)+' 260 '+(48-y):'M18 '+y+'C124 '+y+' 137 24 252 24';
   art+='<path d="'+path+'" stroke="'+c+'" opacity=".65"/><path d="'+path+'" stroke="'+c+'" stroke-width="2" class="stream"/>';
   if(row!==2)art+=dot(266,row?48-y:y,c);
  }
  if(row===2)art+='<path d="M253 23l10 10 19-20" stroke="'+main+'" stroke-width="3"/>';
  return '<svg viewBox="0 0 300 48" fill="none" aria-hidden="true">'+art+'</svg>';
 }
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
 if(scene===0)mark=limit+(row?close:'');
 else mark=row===0?stop:row===1?next:stop+'<path d="M280 14L292 24L280 34" stroke="'+main+'" stroke-width="2"/>';
 return '<svg viewBox="0 0 300 48" fill="none" aria-hidden="true">'+lines+'<circle cx="12" cy="24" r="4" fill="'+main+'"/>'+mark+'</svg>';
}
let studyId='';
// Diagrams are conceptual. Stroke positions and lengths are not measurements.
const studyData=()=>studyId==='post-training'?t:t.opd;
const choices={'post-training':0,'visual-opd':0};
const outcomes=q('#case-outcomes');
function methodFigure(labels,scene,selection){
 const mint='#a5d8c4',coral='#ff966f',paper='#153632',dim='#547c71';
 const opd=studyId==='visual-opd';
 const flow=(a,b,c,d,ink,active=true)=>{
  const mid=(a+c)/2;
  const curve=k=>'M'+a+' '+(b+k)+' C'+mid+' '+(b+2*k)+' '+mid+' '+(d-2*k)+' '+c+' '+(d+k);
  let bundle='';
  for(let i=-3;i<=3;i++)bundle+='<path d="'+curve(2.2*i)+'" stroke="'+ink+'" opacity=".72"/>';
  if(active)bundle+='<path class="stream" d="'+curve(0)+'" stroke="'+ink+'" stroke-width="2.6"/>';
  return bundle;
 };
 const node=(x,y,col,shape)=>'<g transform="translate('+x+' '+y+')" stroke="'+col+'" fill="'+paper+'" stroke-width="1.5">'+
  (shape===0?'<circle r="13"/><circle r="4" fill="'+col+'"/>':shape===1?
  '<rect x="-12" y="-12" width="24" height="24" rx="4" transform="rotate(45)"/><path d="M-6 0H6M0 -6V6"/>':
  '<rect x="-13" y="-13" width="26" height="26" rx="4"/><path d="M-7 2l5 5L7 -5"/>')+'</g>';
 let art='';
 if(scene===1){
  for (let i=0;i<2;i++){
   const y=37+i*82,col=i?mint:coral;
   art+=flow(69,y,221,78,col);
   art+='<g transform="translate(24 '+(y-18)+')" stroke="'+col+'"><rect width="33" height="40" rx="3"/><path d="M7 10h18M7 18h18M7 26h10M6 -5H38V33"/></g>';
  }
  art+=flow(227,78,357,78,mint)+node(223,78,coral,1)+node(361,78,mint,2);
 }else if(scene===2&&opd){
  art+=flow(58,78,205,78,mint)+flow(205,78,357,35,coral)+flow(205,78,357,121,mint);
  art+=node(56,78,mint,0)+node(205,78,coral,1)+node(357,35,coral,2)+node(357,121,mint,0);
 }else if(scene===2){
  for(const [y,c] of [[34,coral],[122,mint]]) art+=flow(53,y,206,78,c)+node(53,y,c,0);
  art+=flow(206,78,357,78,mint)+node(206,78,coral,1)+node(357,78,mint,2);
 }else if(scene===4){
  for(let i=0;i<3;i++){
   const y=25+53*i,active=i===selection,c=active?coral:dim;
   art+=flow(47,78,202,y,c,active)+node(202,y,c,i);
   if(active)art+=flow(214,y,357,78,coral);
  }
  art+=node(47,78,mint,0)+node(357,78,coral,1);
 }else{
  const y=[38,78,118][selection];
  art+=flow(44,78,205,y,coral)+flow(205,y,362,78,mint);
  if(opd)art+=flow(44,78,362,78,dim,false);
  for(let i=0;i<6;i++)art+='<ellipse cx="205" cy="'+y+'" rx="'+(22+i*3)+'" ry="'+(32-i*3)+'" transform="rotate('+(i*18)+' 205 '+y+')" stroke="'+coral+'" opacity=".65"/>';
  art+=node(44,78,coral,0)+node(205,y,coral,selection)+node(362,78,mint,2);
 }
 const legend=labels.map((l,i)=>'<span><b>'+(['A','B','C'][i])+'</b>'+l+'</span>').join('');
 const marks=scene===1?[[40,37],[40,119],[361,78]]:scene===2&&opd?[[56,78],[357,35],[357,121]]:scene===4?[[202,25],[202,78],[202,131]]:[[48,scene===2?34:78],[205,scene===2?78:[38,78,118][selection]],[357,78]];
 art+=marks.map(([x,y],i)=>'<text x="'+(x+(scene===5&&i===1?41:22))+'" y="'+(y-12)+'" font-size="14" font-family="monospace" fill="'+(scene===4&&selection===i?coral:mint)+'">'+('ABC'[i])+'</text>').join('');
 return '<svg viewBox="0 0 410 156" class="method-flow" aria-hidden="true" fill="none" stroke-width="1.2">'+art+'</svg><div class="method-legend">'+legend+'</div>';
}
function renderFigure(){
 const d=studyData(),selected=choices[studyId],branch=d.outcomes[selected];
 const opd=studyId==='visual-opd';
 const roles=['Orchestrator','Lens × Peers','Lens','Autoresearch','Orchestrator','Lens'];
 const tag='<div class="chartlabel">'+roles[step]+' &nbsp; / &nbsp; '+d.studySteps[step][0]+'</div>';
 const tracks=(labels,scene)=>'<div class="tracks">'+labels.map((label,i)=>'<div><span>'+label+'</span>'+pathFigure(scene,i)+'</div>').join('')+'</div>';
 if(step===0){
  graph.innerHTML=tag+(opd?tracks(d.initialPaths,0):'<div class="comparison" data-scene="3">'+['red','green'].map((x,i)=>'<figure>'+apple(x)+'<figcaption>'+t.parts[i]+'</figcaption></figure>').join('')+'</div>')+'<div class="question">'+(opd?d.firstCaption:t.question)+'</div>';
 }else if(step===3){
  graph.innerHTML=tag+tracks(d.diagramLabels[2],opd?3:1);
 }else{
  const labels=step===4?d.outcomes.map(o=>o.label):step===5?branch.nodes:d.diagramLabels[step-1];
  graph.innerHTML=tag+methodFigure(labels,step,selected);
  if(step===4)graph.querySelectorAll('.method-legend span')[selected].classList.add('selected');
 }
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
 all('[data-result]').forEach((b,i)=>b.querySelector('span').textContent=d.outcomes[i].label);
 q('.studyfoot>span').textContent=t.caseUI[3];
 metrics.open=false;
 q('#metrics summary').innerHTML=d.notes+ico('chevron',16);
 q('#data-detail').innerHTML=`<p>${d.dataNote}</p><p>${d.studyNote}</p>`;
 advance(0);
}
function advance(k){
 step=k;
 const d=studyData(),branch=choices[studyId],o=d.outcomes[branch];
 const [,title,body]=k===4?['',o.title,o.body]:k===5?['',o.proposal,o.method]:d.studySteps[k];
 all('[data-phase]').forEach((b,i)=>b.setAttribute('aria-pressed',i===k));
 all('[data-result]').forEach((b,i)=>b.setAttribute('aria-pressed',k>=4&&i===branch));
 q('#case-caption').textContent=t.caseUI[k>=4?2:0];
 q('#study-step').innerHTML='<small>'+(k>=4?o.label:t.history)+' · 0'+(k+1)+' / 06</small><h3>'+title+'</h3><p>'+body+'</p>';
 nextBtn.innerHTML=k===5?t.restart+ico('restart',18):(k===4?t.caseUI[1]:t.next)+ico('arrow',18);
 renderFigure();
 if(k>=4)stop();
}
outcomes.onclick=event=>{
 const target=event.target.closest('[data-result]');
 if(!target)return;
 choices[studyId]=+target.dataset.result;
 advance(step===5?5:4);
};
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
playBtn.onclick=()=>{if(playing)stop();else{if(step===5)advance(0);autoplay()}};
q('#replay').onclick=()=>{stop();advance(0);if(!reduced.matches)autoplay()};
nextBtn.onclick=()=>{stop();advance((step+1)%6)};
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
