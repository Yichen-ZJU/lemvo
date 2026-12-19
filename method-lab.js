/* A deterministic example of the research process, run locally. */
(() => {
'use strict';
const grid = [
 {id:'A',score:96,topic:0,answer:0},
 {id:'B',score:93,topic:0,answer:0},
 {id:'C',score:89,topic:1,answer:1},
 {id:'D',score:84,topic:2,answer:2}
];
function select(mode, changed) {
 const rows = grid.map(x=>changed && x.id==='B' ? {...x,answer:2} : x);
 const chosen=[],seen=new Set();
 const field=[null,'topic','answer'][mode];
 while(chosen.length<3){
   const candidates=rows.filter(x=>!chosen.includes(x));
   const fresh=candidates.filter(x=>field && !seen.has(x[field]));
   const next=(fresh.length?fresh:candidates).reduce((a,b)=>a.score>b.score?a:b);
   chosen.push(next);
   if(field)seen.add(next[field]);
 }
 return {rows,chosen,coverage:new Set(chosen.map(p=>p.answer))};
}
function trace(p,i) {
 const end=[20,50,80][p.answer];
 const start=12.5+i*25;
 return Array.from({length:7},(_,k)=>{
   const h=(k-3)*.75, bow=(i%2?1:-1)*h*2.2;
   return '<path d="M0 '+(start+h)+' C44 '+(start+h+bow)+' 55 '+(end+h-bow)+' 100 '+(end+h)+'"/>';
 }).join('');
}
const paper='<svg aria-hidden="true" viewBox="0 0 34 40" fill="none" stroke="currentColor"><path d="M3 2h19l9 9v27H3zM22 2v10h9"/><path d="M8 17h17m-17 5h17m-17 5h12" stroke-width="1.7"/></svg>';
const chevron='<svg aria-hidden="true" width="18" height="18" viewBox="0 0 20 20" stroke="currentColor" fill="none" stroke-width="1.6"><path d="M3 10h14M11 4l6 6-6 6"/></svg>';
window.LemvoMethodLab = (root,t,manual,changes) => {
 let mode=0,changed=false;
 root.innerHTML=`
 <div class="lab-wrap wrap">
  <div class="lab-head">
   <div class="section-label"><span>LEMVO /</span> ${t.tag}</div>
   <h2 id="lab-title">${t.heading}</h2>
   <p>${t.lead}</p>
  </div>
  <div class="lab-steps" role="group" aria-label="${t.choose}">
   ${t.stages.map((s,i)=>`<div><button type="button" aria-controls="lab-display lab-copy-${i}" data-lab="${i}"><span>0${i+1}</span><b>${s[0]}</b>${chevron}</button><div id="lab-copy-${i}" class="lab-copy"><h3>${s[1]}</h3><p>${s[2]}</p></div></div>`).join('')}
  </div>
  <figure class="lab-board" aria-label="${t.question}">
   <div class="lab-top"><span>${t.case}</span><span id="lab-index"></span></div>
   <h3>${t.question}</h3>
   <div id="lab-display" aria-live="polite" aria-atomic="true"></div>
   <div class="lab-switch">
    <button type="button" id="change-paper" role="switch" aria-controls="lab-display"><span aria-hidden="true"></span>${t.flip}</button>
   </div>
  </figure>
  <div class="lab-bottom">
   <p>${t.note}</p>
   <div><a href="${manual}" class="text-link">${t.guide} ${chevron}</a><a href="${changes}" class="text-link">${t.changes} ${chevron}</a></div>
  </div>
 </div>`;
 const link=root.querySelector('#change-paper');
 const buttons=[...root.querySelectorAll('[data-lab]')];
 function paint(){
  const {rows,chosen,coverage}=select(mode,changed);
  const labels=t.labels;
  root.querySelector('#lab-index').textContent='0'+(mode+1)+' / 03';
  buttons.forEach((b,i)=>{
   b.setAttribute('aria-pressed', String(i===mode));
   b.parentElement.classList.toggle('on', i===mode);
   b.nextElementSibling.hidden=i!==mode;
   b.nextElementSibling.querySelector('p').textContent=changed&&i===0?t.newQuestion:t.stages[i][2];
  });
  link.setAttribute('aria-checked',String(changed));
  root.querySelector('#lab-display').innerHTML=`
    <div class="lab-cols"><span>${labels[0]}</span><span>${labels[1]}</span></div>
    <div class="lab-chart">
     <ol class="lab-sources">${rows.map(p=>`<li class="${chosen.includes(p)?'in':'out'} ${p.id==='B'&&changed?'swapped':''}">${paper}<b>${p.id}</b><span>${p.score}</span><span class="lab-sr"> · ${t.targets[p.answer]}</span></li>`).join('')}</ol>
     <svg class="lab-wires" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${rows.map((p,i)=>`<g class="${chosen.includes(p)?'in':'out'} ${p.id==='B'&&changed?'swapped':''}">${trace(p,i)}</g>`).join('')}</svg>
     <ol class="lab-targets">${t.targets.map((name,i)=>`<li class="${coverage.has(i)?'in':'out'}"><i aria-hidden="true"></i><b>${name}</b><span>${chosen.filter(p=>p.answer===i).length}</span></li>`).join('')}</ol>
    </div>
    <div class="lab-data"><span>${labels[3]} <strong>${chosen.map(p=>p.id).sort().join(' · ')}</strong></span><span>${labels[2]} <strong>${coverage.size} / 3</strong></span></div>
    <div class="lab-conclusion">${(changed?t.alternate:t.comparison)[mode]}</div>`;
 }
 buttons.forEach((b,i)=>b.onclick=()=>{mode=i;paint()});
 link.onclick=()=>{changed=!changed;paint()};
 paint();
};
})();
