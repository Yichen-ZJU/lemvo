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
const ids=['workflow','walkthrough','skills','start'];
const paths=['research-orchestrator/templates/lemvo-lens.py','research-orchestrator/templates/lemvo-peers.py','autoresearch/SKILL.md','research-orchestrator/SKILL.md','paper-production/SKILL.md'];
const subids=['prepare','peers','optimize','reflect','write'];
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
   <div class="eyebrow"><a href="${base}CHANGELOG.md" target="_blank" rel="noopener"><i></i>v3.6.0</a><b></b>${t.eyebrow}</div>
   <h1>${t.line1}<br><em>${t.line2}</em></h1>
   <p>${t.sub}</p>
   <div class="ctas"><a class="btn primary" href="#start">${t.start} ${ico('arrow',20)}</a><a class="btn ghost" href="#walkthrough" id="replay">${ico('play',16)} ${t.watch}</a></div>
 </div>
 <figure class="plate">
   <div class="dot-grid"></div>
   <svg viewBox="0 0 1000 700" aria-hidden="true" class="axis">
    <path d="M38 350H960M500 38V662" stroke-dasharray="3 6"/><circle cx="500" cy="350" r="302" stroke-dasharray="3 7"/>
    <path d="M48 50h20m-10-10v20m883 0V40m-10 10h20M48 650h20m-10-10v20m883 0v-20m-10 10h20M488 350h24m-12-12v24" stroke-width="1.7"/>
   </svg>
   <img class="form" src="assets/loops.webp" width="1620" height="1134" alt="${t.figalt}" fetchpriority="high">
   <canvas class="particles" aria-hidden="true"></canvas>
   <svg viewBox="0 0 1000 700" class="orbits" aria-hidden="true">
    <path d="M157 104h90l55 92M850 578h-93l-62-95" fill="none" stroke="currentColor" stroke-width="1.2"/>
    <g fill="#f8f7f2" stroke-width="3"><circle cx="302" cy="196" r="6" stroke="#cd411c"/><circle cx="695" cy="483" r="6" stroke="#0e5852"/></g>
    <g id="orbit-mark" fill="#173c38"><circle r="14" fill="none" stroke="currentColor"/><circle r="7" stroke="#fff" stroke-width="2.5"/></g>
   </svg>
   <figcaption><a href="#optimize"><b>01</b> ${t.figure[0]}</a><a href="#reflect"><b>02</b> ${t.figure[1]}</a></figcaption>
   <button id="motion" aria-label="${t.motion[0]}">${ico('pause',14)}</button>
 </figure>
</section>
<div class="stats wrap">${t.bar.map((x,i)=>`<a href="#${['skills','start','continuity','continuity'][i]}"><strong>${['114','2','2','1'][i]}</strong> ${x}</a>`).join('')}</div>
<section class="wrap section split flow" id="workflow">
 <div><span id="capabilities"></span>${kicker('01',t.process)}<h2>${t.processTitle}</h2><p class="body">${t.processDesc}</p>
 <div class="engraving" aria-hidden="true"></div></div>
 <div class="phases">${t.steps.map(([head,tool,txt,note],i)=>`<details id="${subids[i]}" ${i===0?'open':''}>
 <summary><small>0${i+1}</small><div><b>${head}</b><span>${tool}</span></div><i></i></summary>
 <div class="phase-text"><p>${txt}</p><p>${note}</p>${ext(base+'codex/skills/'+paths[i],t.viewSkill)}</div>
 </details>`).join('')}</div>
</section>
<section id="walkthrough" class="study"><div class="section wrap">
 <div class="studyhead"><div>${kicker('02',t.study)}<h2>${t.studyTitle}</h2></div><p class="body">${t.studyDesc}</p></div>
 <div class="lab" id="demo-player">
 <div class="sequence" role="group" aria-label="${t.replayTag}">${t.studySteps.map((x,i)=>`<button data-phase="${i}"><span>0${i+1}</span> ${x[0]}</button>`).join('')}</div>
 <div class="record">
  <div class="record-copy"><div id="study-step" aria-live="polite"></div>
   <div class="controls"><button class="btn" id="demo-toggle" aria-label="${t.watch}">${ico('play',17)}</button><button id="demo-next"></button></div></div>
  <div id="study-chart" aria-label="${t.studyChart}"></div>
 </div>
 </div>
 <div class="studyfoot"><span>UCI · Optical Recognition of Handwritten Digits</span><div>${ext(tree+'demonstration/example/',t.run)} ${ext(tree+'demonstration/',t.demo)}</div></div>
</div></section>
<section id="continuity" class="section wrap split continuity">
<div>${kicker('03',t.mode)}<h2>${t.modeTitle}</h2><p class="body">${t.modeText}</p><div class="links">${ext(tree+'console/',t.console)} ${ext(tree+'desktop/',t.windows)}</div></div>
<div class="modes">${t.modes.map((x,i)=>`<div class="mode"><span class="modeFigure"></span><div><div class="mode-title"><h3>${x[0]}</h3><code>${i?'unattended':'guided'}</code></div><p>${x[1]}</p></div></div>`).join('')}</div>
</section>
<section id="skills" class="wrap section library">${kicker('04',t.library)}
 <div class="libtop"><div><h2>${t.skillsTitle}</h2><p class="body">${t.skillsDesc}</p></div>${engineSwitch('library')}</div>
 <div class="filter"><label>${ico('search',21)}<input id="skill-search" type="search" aria-label="${t.search}" placeholder="${t.search}" autocomplete="off"></label>
 <label class="select"><select id="topic" aria-label="${t.all}"><option value="">${t.all}</option>${D.groups.map(g=>`<option value="${g.id}">${g[lang]} (${g.skills.length})</option>`).join('')}</select>${ico('chevron',17)}</label></div>
 <div class="numbers"><span id="skills-count" role="status"></span><a href="demo/release-snapshot.json" target="_blank">${t.source} ${ico('out',13)}</a></div>
 <div id="skill-grid"></div><button class="btn ghost" id="show-skills"></button>
</section>
<section class="setup" id="start"><div class="wrap section split"><div id="engines">${kicker('05',t.setup)}
 <h2>${t.setupTitle}</h2><p class="body">${t.setupText}</p>${ext(manual+'#quickstart',t.guide)}
 </div><div class="install">
 ${engineSwitch('install')}${codeblock('install-code')}
 <p>${t.say}</p><blockquote>${t.prompt}</blockquote>
 <details id="continuation-details"><summary>${t.long}<i></i></summary><p>${t.longText}</p>${codeblock('resident-code')}${ext(manual+'#run-modes',t.explain)}</details>
 <details id="mcp-details"><summary>${t.optional}<i></i></summary><p>${t.optionalText}</p>${ext(manual+'#research-tools',t.explain)}</details>
 </div></div>
</section></main>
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
const phases=all('.phases details');
function followAnchor(){
 updateLinks();
 const id=location.hash.slice(1), replacement = new Map([['research-tools','prepare'],['example','walkthrough'],['writing','write'],['run-modes','continuity'],['install','start'],['direction-panel','reflect'],['writing-title','write'],['narrative-lenses-title','write'],['continuity-title','continuity']]).get(id);
 const target=document.getElementById(replacement||id);
 if (target&&replacement)target.scrollIntoView();
 if(target?.tagName==='DETAILS') target.open=true;
 if(target&&target.closest('.phases')){phases.forEach(x=>x.open=x===target);requestAnimationFrame(()=>target.scrollIntoView({block:'center'}))}
}
window.addEventListener('hashchange',followAnchor);
all('.plate a').forEach(a=>a.onclick=()=>{if(a.hash===location.hash)followAnchor()});
function linePlate(i){
 let svg='';
 for(let j=0;j<42;j++){
  let d='';
  for(let k=0;k<=120;k++){
   const u=k/120,v=j/41,x=330*u+5, w=(u-.5)*7;
   const y=60- ([
     47*Math.cos(1.5*w-2.8*v)*Math.exp(-.32*w*w),
     38*Math.sin(2*w+4*v)*Math.exp(-.08*w*w),
     45*Math.sin(w*2.8+v*1.7)*Math.exp(-.12*(w-1)**2),
     38*Math.sin(w-5*v+.6)*Math.cos(1.5*w),
     (v-.5)*44*Math.sin(w*1.8+2)
   ][i]+(v-.5)*18);
   d+=(k?'L':'M')+x.toFixed(1)+' '+y.toFixed(1);
  }
  svg+=`<path d="${d}" stroke="${j<19?'#e25025':'#216961'}"/>`;
 }
 q('.engraving').innerHTML=`<svg viewBox="0 0 340 120" fill="none" stroke-width=".62">${svg}</svg>`;
}
linePlate(0);
phases.forEach((d,i)=>d.ontoggle=()=>{
 if(!d.open)return;
 phases.forEach(s=>{if(s!==d)s.open=false});linePlate(i)
});
all('.modeFigure').forEach((node,j)=>{
 let parts='';
 for(let k=0;k<16;k++)parts+=`<ellipse cx="${j?37:22+2*k}" cy="37" rx="17" ry="30" transform="rotate(${j?11.25*k:39} 37 37)"/>`;
 node.innerHTML=`<svg viewBox="-6 -6 86 86" stroke="currentColor" stroke-width="1.1" fill="none" aria-hidden="true">${parts}</svg>`;
});
// The particle paths use the same coordinate system as the printed plate.
// Cache the tangent and normal along its spine once, including the crossing.
function loopParticles(plate,canvas){
 const g=canvas.getContext('2d');
 if(!g)return {interval:16,draw(){},rest(){}};
 const tau=2*Math.PI,N=2048,{sin,cos}=Math;
 const spine=Array.from({length:N+1},(_,i)=>{
  const a=i*tau/N,[x,y]=window.loopPoint(a),[u,v]=window.loopPoint(a+.001);
  const d=Math.hypot(u-x,v-y);
  return {x,y,nx:(y-v)/d,ny:(u-x)/d,width:82-17*cos(4*a+.38)+14*sin(3*a-.22)};
 });
 let seed=30306;
 function random(){seed=(Math.imul(1664525,seed)+1013904223)>>>0;return seed/4294967296}
 const points=Array.from({length:840},(_,i)=>{
  // Small streams travel in loose clusters, with a slower veil of scattered grains.
  const veil=i%4===0,group=i%13;
  return {
   t:veil?random()*tau:group*tau/13+(random()+random()-1)*.68,
   speed:veil ? .27+random()*.39 : .8+group%5*.115+random()*.05,
   phase:random()*tau,spread:veil?1.05+random()*.58:random()**1.6*.98,
   size:veil ? .84+random()*1.64 : 1.08+random()**3*2.98,
   pale:!veil&&i%3===0,veil,dx:0,dy:0
  };
 });
 let compact=false,pointer;
 function size(){
  const width=plate.getBoundingClientRect().width;
  compact=width<500;
  const pixels=Math.min(1600,Math.round(width*Math.min(devicePixelRatio||1,2)));
  if(!pixels||(pixels===canvas.width&&canvas.height===Math.round(pixels*.7)))return;
  canvas.width=pixels;canvas.height=Math.round(pixels*.7);
  g.setTransform(pixels/1000,0,0,pixels/1000,0,0);
 }
 size();
 new ResizeObserver(size).observe(plate);
 plate.addEventListener('pointermove',e=>{
  if(e.pointerType==='touch')return;
  const b=canvas.getBoundingClientRect();
  pointer={x:(e.clientX-b.left)*1000/b.width,y:(e.clientY-b.top)*700/b.height};
 });
 plate.addEventListener('pointerleave',()=>pointer=null);
 return {
  get interval(){return compact?31:15},
  rest(){g.clearRect(0,0,1000,701)},
  draw(angle,dt){
   g.clearRect(0,0,1000,701);
   const count=compact?380:points.length,ease=1-Math.exp(-dt/118);
   for(let i=0;i<count;i++){
    const p=points[i],a=(p.t+angle*p.speed)%tau;
    const f=a*N/tau,j=f|0,k=f-j,s=spine[j],b=spine[j+1];
    // The stream narrows across the waist and blooms towards the two bends.
    const u=p.phase+angle*1.6+a*2;
    const radius=s.width*p.spread*(p.veil?1:.22+.81*Math.abs(cos(a)));
    const lateral=radius*cos(u),depth=sin(u);
    let x=s.x+(b.x-s.x)*k+s.nx*lateral+.35*radius*depth;
    let y=s.y+(b.y-s.y)*k+s.ny*lateral+.27*radius*depth;
    let dx=0,dy=0;
    if(pointer){
     const rx=x-pointer.x,ry=y-pointer.y,rr=rx*rx+ry*ry;
     if(rr<22000){
      const push=(1-rr/22000)**2;
      dx=(rx*.86-ry*.54)*push;dy=(ry*.86+rx*.54)*push;
     }
    }
    p.dx+=(dx-p.dx)*ease;p.dy+=(dy-p.dy)*ease;
    x+=p.dx;y+=p.dy;
    const color=x<500?'#d9380b':'#004e49';
    const r=p.size*(.95+.18*depth)*(compact?1.34:1);
    g.globalAlpha=(p.veil ? .52 : .82)+.15*depth;
    g.beginPath();g.arc(x,y,r,0,tau);
    g.fillStyle=p.pale?'#fff9e7':color;g.fill();
    if(!p.veil&&p.size>3.32){
     g.strokeStyle=p.pale?color:'#fff9e7';g.lineWidth=1.4;g.stroke();
    }
   }
  }
 };
}
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
let heroPlaying=!reduced.matches,shown=false,frame,last=0,angle=1.2;
const mark=q('#orbit-mark'),motion=q('#motion'),plate=q('.plate');
const dust=loopParticles(plate,q('.particles'));
function place(){
 const [x,y]=window.loopPoint(angle);
 mark.setAttribute('transform',`translate(${x},${y})`);
}
function orbit(now){
 const elapsed=last?now-last:0;
 if(!last||elapsed>=dust.interval){
  const dt=Math.min(elapsed,60);
  angle+=dt*.00042;
  last=now;place();dust.draw(angle,dt);
 }
 frame=requestAnimationFrame(orbit);
}
function setMotion(){
 cancelAnimationFrame(frame);last=0;
 motion.innerHTML=ico(heroPlaying?'pause':'play',15);
 motion.setAttribute('aria-label',t.motion[heroPlaying?0:1]);place();
 if(!heroPlaying)dust.rest();
 if(heroPlaying&&shown&&!document.hidden)frame=requestAnimationFrame(orbit);
}
new IntersectionObserver(([entry])=>{shown=entry.isIntersecting;setMotion()}).observe(plate);
reduced.addEventListener('change',()=>{heroPlaying=!reduced.matches;setMotion()});
document.addEventListener('visibilitychange',setMotion);
motion.onclick=()=>{heroPlaying=!heroPlaying;setMotion()};
setMotion();

// Render saved development and held-out measurements. The grid is illustrative.
function digit(blur){
 const a=['00149000','006fe000','02fbc000','09d7a000','7ffffec0','045bf400','000ac000','0008e000'].join('').split('').map(x=>parseInt(x,16));
 let html='';
 a.forEach((v,i)=>{
  if(blur){
   let sum=0,total=0;
   for(let y=-2;y<=2;y++)for(let x=-2;x<=2;x++){
    const weight=Math.exp(-(x*x+y*y)/1.28), clamp=k=>Math.max(0,Math.min(7,k));
    sum+=weight*a[8*clamp((i>>3)+y)+clamp((i%8)+x)];total+=weight;
   }
   v=sum/total;
  }
  html+=`<i style="opacity:${(.05+v/16).toFixed(3)}"></i>`;
 });
 return `<div><div class="digit" aria-hidden="true">${html}</div>${blur?t.blur:t.clean}</div>`;
}
let step=0,sigma='avg',timer,playing=false;
const graph=q('#study-chart'),playBtn=q('#demo-toggle'),nextBtn=q('#demo-next');
function chart(){
 if(!step){graph.innerHTML=`<span class="chartlabel">${t.sample} · 8 × 8</span><div class="digits">${digit(false)} ${ico('arrow',26)} ${digit(true)}</div>`;return}
 const key=['','inner',sigma,'final'][step], [a,b]=D.demo[key], labels=[[],[t.baseline,t.single],[t.single,t.multi],[t.baseline,t.multi]][step];
 const cuts=['0.5','0.8','1.1','avg'];
 graph.innerHTML=`<span class="chartlabel">${step===3?t.test:t.dev} · ${t.acc} · n = ${step===3?'1,797':'765'}</span>
 ${step===2?`<div class="sigmas" role="group" aria-label="σ">${cuts.map(s=>`<button data-sigma="${s}" aria-pressed="${s===sigma}">${s==='avg'?t.avg:'σ '+s}</button>`).join('')}</div>`:'<div class="sigma">σ = 0.8</div>'}
 <div class="bars">${[a,b].map(([n],i)=>`<div><div class="pair"><span>${labels[i]}</span><strong>${n.toFixed(2)}%</strong></div><div class="track"><i style="width:${n}%"></i></div></div>`).join('')}</div>`;
 all('[data-sigma]').forEach(b=>b.onclick=()=>{stop();sigma=b.dataset.sigma;chart();q('[data-sigma="'+sigma+'"]').focus({preventScroll:true})});
}
function stop(){
 clearTimeout(timer); playing=false;playBtn.innerHTML=ico('play',16);playBtn.setAttribute('aria-label',t.watch);
}
function advance(k){
 step=k;
 const [name,h,p]=t.studySteps[k];
 all('[data-phase]').forEach((b,i)=>b.setAttribute('aria-pressed',i===step));
 q('#study-step').innerHTML=`<small>${t.replayTag} · 0${step+1} / 04</small><h3>${h}</h3><p>${p}</p>`;
 nextBtn.innerHTML=step===3?t.restart+ico('restart',18):t.next+ico('arrow',18);
 chart();
 if(step===3)stop();
}
function autoplay(){
 clearTimeout(timer);
 playing=true;playBtn.innerHTML=ico('pause',16);playBtn.setAttribute('aria-label',t.motion[0]);
 const tick=()=>{advance(step+1);if(playing)timer=setTimeout(tick,7600)};
 timer=setTimeout(tick,7600);
}
advance(0);
playBtn.onclick=()=>{if(playing)stop();else{if(step===3)advance(0);autoplay()}};
q('#replay').onclick=()=>{stop();advance(0);autoplay()};
nextBtn.onclick=()=>{stop();advance((step+1)%4)};
all('[data-phase]').forEach(b=>b.onclick=()=>{stop();advance(+b.dataset.phase)});
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});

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
