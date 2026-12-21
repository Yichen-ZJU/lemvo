/* An illustrated comparison, independent of the visitor's projects. */
(() => {
'use strict';
const series = (n,f)=>Array.from({length:n},(_,i)=>f(i)).join('');
const symbol = '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M3 12h17m-7-7 7 7-7 7"/></svg>';
function fieldStudy() {
 const wing=series(9,i=>`<path d="M${93+i*6} ${105-i*2}q-3 14 ${-21+i*1.8} ${22-i}"/>`);
 const shafts=series(14,i=>`<path d="M${127+i*2.6} ${116-i*1.5}q0 5 -4 9" opacity="${.3+.6*Math.sin(i*.22)}"/>`);
 const chirp=series(91,i=>{
   const x=i*2.11+365;
   const tone = (center, duration) => Math.exp(-Math.pow((i-center)/duration,2));
   const a=1.1+(tone(19,7)*24+tone(38,5)*44+tone(53,7)*64+tone(70,6)*32)*(.72+.28*Math.cos(i*2.67));
   return `<path d="M${x.toFixed(1)} ${(108-a).toFixed(1)}v${(2*a).toFixed(1)}" stroke="${i>32&&i<64?'#ff945f':'#bde4cb'}"/>`;
 });
 const rings=series(2,i=>`<g transform="translate(${i?460:120} 108)">
  <circle r="89" stroke-opacity=".38"/><circle r="99" stroke-opacity=".52" stroke-dasharray="1 5.48"/>
  <path d="M0-103v9m0 188v9m-103-103h10m186 0h10" stroke-opacity=".75"/></g>`);
 const wires=series(11,i=>{
   const f=i-5;
   return `<path d="M213 ${108+f*.8}c46 ${f*7} 106 ${-f*7} 154 0"/>`;
 });
 return `<svg class="evo-plate" viewBox="0 0 580 216" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke="#aedacc" aria-hidden="true">
   <defs>
    <clipPath id="evo-disc"><circle cx="120" cy="108" r="89"/></clipPath>
    <pattern id="evo-etch" width="3.4" height="3.4" patternUnits="userSpaceOnUse" patternTransform="rotate(29)"><path d="M0 0V4" stroke-width="1.2" stroke="#22584f"/></pattern>
   </defs>
   ${rings}
   <g clip-path="url(#evo-disc)">
     <g opacity=".36" stroke-width=".8">${series(14,i=>`<path d="M25 ${87+i*7}q24 -23 43 -14t60 4t47 2t49 -9"/>`)}</g>
     <circle cx="88" cy="59" r="18" fill="#ff955e" stroke="none"/>
     <path fill="#103c37" d="M18 136l43-42 18 6 22-26 42 48 41-21 35 34v65H18z" stroke-opacity=".65"/>
     <path d="M26 141l35-47-4 16 8-9 5 6 9-7m0 0 22-26-3 22 6-8 9 12" stroke-opacity=".64"/>
     <path d="M42 146c19 10 111 15 172-7m-176 7q71 33 181-6" fill="#7eb4a2" stroke-width="1.8"/>
     <path d="M162 152q19-10 22-24m-4 10q9-4 12-9" stroke-width="1.6"/>
     <path d="M177 144q-13-3-15-12 12 2 15 12m7-5q5-11 15-10-3 8-15 10" fill="#a6c8af"/>
   </g>
   <g stroke="#f8ebc4" stroke-width="1.4">
     <path d="M119 134l-3 19 10 2m9-23 2 18 9 3m-30 0-6 2m26-4-5 3" stroke-width="1.9"/>
     <path d="M100 101 34 144l15 1 51-18 26-15" fill="#14473e"/>
     <path d="M99 108 43 144m60-33-44 28" stroke="#9ec9b9"/>
     <path d="M72 125q17-12 26-30 10-15 26-20 8-20 26-18 19 2 19 24l-1 20q-1 22-25 34-28 13-48-11z" fill="#c3dbbd"/>
     <path d="M113 81q12-5 15-15c7-13 33-16 41 8l-2 14q-17-6-23 14z" fill="#133d35" stroke="none"/>
     <path d="M144 74c-4 15 12 15 23 8l1 23c-3 14-12 22-24 27-17 4-25-15-18-28s6-22 18-30Z" fill="#fd8852" stroke="none"/>
     <path d="M165 72l24 5-23 4" fill="#fac172" stroke="#fac172"/>
     <path d="M167 77h20" stroke="#153f37"/>
     <circle cx="155" cy="69" r="4" fill="#0a2d28" stroke-width="1"/>
     <circle cx="156" cy="68" r="1.15" fill="#fff" stroke="none"/>
     <path d="M83 116q21-38 46-34 17 2 16 18c-2 17-38 22-75 31z" fill="#20584e" stroke-width="1.6"/>
     <path d="M130 90q-24 1-49 32m57-26q-29-5-52 26m44-12q-35 9-58 20" stroke-width="1.2"/>
     <g stroke="#bfddc6" stroke-width=".85">${wing}</g>
     <g stroke="#994224" stroke-width=".75">${shafts}</g>
     <path d="M103 119q33 2 24 20-19-3-24-20z" fill="url(#evo-etch)" stroke="none"/>
   </g>
   <g class="evo-wires" stroke="#99d6be" stroke-opacity=".76" stroke-width=".85">${wires}</g>
   <g stroke="#a7ddcb" opacity=".25" stroke-width=".8">${series(7,i=>`<path d="M${393+22*i} 54v108"/>`)}</g>
   <g class="evo-call" stroke-width="1.5">${chirp}</g>
   <circle cx="290" cy="108" r="17" stroke="#f9ede1" stroke-width=".7" fill="#123d37"/>
   <path d="M282 108h16m-6-6 6 6-6 6" stroke="#ff9e72" stroke-width="1.8"/>
 </svg>`;
}
window.LemvoMethodLab = (root,t,manual) => {
 root.innerHTML=`
  <div class="evo-wrap wrap">
   <div class="evo-copy">
    <div class="section-label"><span>LEMVO /</span> ${t.tag}</div>
    <h2 id="lab-title">${t.heading.join('<br>')}</h2>
    <p>${t.lead}</p>
    <ol>${t.steps.map(([title,desc],i)=>`<li><span>0${i+1}</span><div><h3>${title}</h3><p>${desc}</p></div></li>`).join('')}</ol>
   </div>
   <figure class="evo-board">
    <figcaption><span>${t.example}</span><span>${t.illustration}</span></figcaption>
    ${fieldStudy()}
    <div class="evo-legend">${t.labels.map(label=>`<span>${label}</span>`).join('')}</div>
    <div class="evo-trial">
      <h3 id="evo-prompt">${t.question}</h3>
      <div class="evo-options" role="group" aria-labelledby="evo-prompt">${t.choices.map((label,i)=>`<button type="button" aria-controls="evo-answer" data-outcome="${i}"><span></span>${label}</button>`).join('')}</div>
    </div>
    <div id="evo-answer" aria-live="polite" aria-atomic="true"></div>
   </figure>
   <div class="evo-foot">
     <p>${t.note}</p>
     <div><a href="${manual}" class="text-link">${t.guide} ${symbol}</a><a href="#architecture" class="text-link">${t.more} ${symbol}</a></div>
   </div>
  </div>`;
 const buttons=[...root.querySelectorAll('[data-outcome]')];
 const answer=root.querySelector('#evo-answer');
 function choose(index){
   buttons.forEach((btn,i)=>btn.setAttribute('aria-pressed',String(i===index)));
   const [title,body]=t.responses[index];
   answer.innerHTML=`<div><span>${t.next} ${symbol}</span><h4>${title}</h4><p>${body}</p></div>`;
 }
 buttons.forEach((btn,i)=>btn.addEventListener('click',()=>choose(i)));
 choose(0);
 if('IntersectionObserver' in window){
   const observer=new IntersectionObserver((entries)=>{
     if(!entries.some(e=>e.isIntersecting))return;
     root.classList.add('evo-shown');
     observer.disconnect();
   },{threshold:.12});
   observer.observe(root);
 }
};
})();
