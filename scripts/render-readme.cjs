// Rebuild the GitHub artwork with node scripts/render-readme.cjs, without external packages.
const fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'..'),dir=path.join(root,'assets');
const {sin,cos,hypot,PI}=Math,tau=2*PI;
const ink='#102e2b',spruce='#106960',red='#dc461e',brick='#bc381b',cream='#f8f7f1',hair='#bbc7bb';
const family="Arial, 'Helvetica Neue', 'Noto Sans SC', 'Microsoft YaHei', 'Hiragino Sans', 'Yu Gothic', 'Malgun Gothic', sans-serif";
const mono="Consolas, 'SFMono-Regular', 'Liberation Mono', monospace";
const serif="Georgia, 'Times New Roman', serif";
function letter(x,y,txt,sz,w=400,color=ink,type=family,extra='') {
  return `<text x="${x}" y="${y}" font-family="${type}" font-size="${sz}" fill="${color}" font-weight="${w}" ${extra}>${txt}</text>`;
}
function line(d,color=hair,w=1,extra='') {return `<path d="${d}" stroke="${color}" stroke-width="${w}" fill="none" ${extra}/>`}
function circ(x,y,r,c,extra=''){return `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" ${extra}/>`}
function plus(x,y,n=6){return line(`M${x-n} ${y}h${n*2}M${x} ${y-n}v${n*2}`,'#789187',1.3)}
function logo(x,y,scale=1){
  return `<g transform="translate(${x} ${y}) scale(${scale})"><path fill="${ink}" d="M-11 -13C-2 -25 18 -27 18 -9C18 1 10 12 -1 14C12 7 11 -14 -11 -13ZM11 13C2 25 -18 27 -18 9C-18 -1 -10 -12 1 -14C-12 -7 -11 14 11 13Z"/><path fill="${ink}" d="M-18 8C-32 3 -15 -19 1 -13C-8 -14 -20 -5 -18 8ZM18 -8C32 -3 15 19 -1 13C8 14 20 5 18 -8Z"/><path fill="#4b7968" d="M-11 -1Q-8 12 4 13L0 17Q-15 15 -11 -1M11 1Q8 -12 -4 -13L0 -17Q15 -15 11 1"/></g>`;
}
const labels={
 en:['AI research agent','Run the experiment.','Rethink the next one.','Inner loop','Outer loop','Single strength','Multiple strengths','Development accuracy','Test errors','Clean training','Multiscale','63 fewer errors','Replay the study'],
 zh:['开源科研助手','内循环做实验，','外循环定方向。','实验内循环','反思外循环','单一强度','多种强度','开发集准确率','测试集错误数','原始训练','多强度增强','少错 63 个','回放实验'],
 ja:['AI 研究アシスタント','実験を重ね、','次の問いを磨く。','内側のループ','外側のループ','単一の強度','複数の強度','開発セットの正解率','テストの誤り','元のデータ','複数の強度','誤りが 63 件減少','実験を再生'],
 ko:['AI 연구 에이전트','실험을 거듭하고','다음 질문을 찾다.','실험 루프','방향 설정 루프','한 가지 강도','여러 강도','개발 세트 정확도','테스트 오류 수','기본 학습','다중 강도','오류 63건 감소','실험 다시 보기']
};
function svg(w,h,title,body){
 return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-labelledby="title">
<title id="title">${title}</title>
<rect width="${w}" height="${h}" rx="18" fill="${cream}"/>
${body}
</svg>\n`;
}
function dots(id){return `<defs><pattern id="${id}" x="0" y="0" width="17" height="17" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" fill="#7c9990" r=".83" opacity=".48"/></pattern></defs>`;}
function center(t) {
 const a=244*cos(t), b=112*sin(2*t)+8*sin(t);
 return [847+.951*a+.309*b,257-.309*a+.951*b];
}
function ribbon(t,u) {
 const [x,y]=center(t),[xx,yy]=center(t+.001),dd=hypot(yy-y,xx-x);
 const ang=u+2*t+sin(2*t)*.55+.64;
 const r=53-14*cos(4*t+.3)+9*sin(3*t);
 const a=r*(cos(ang)+.2*cos(3*ang+2*t)),b=r*sin(ang);
 return [x+(y-yy)*a/dd+.65*b,y+(xx-x)*a/dd+.51*b];
}
const n=x=>Math.round(x*10)/10;
function trace(a,b,count,fn) {
 let d='',q=0;
 for(let j=0;j<=count;j++){
  let p=fn(a+(b-a)*j/count).map(n);
  if(!j)d+='M'+p.join(' ')+'l';
  else d+=(j===1?'':' ')+n(p[0]-q[0])+' '+n(p[1]-q[1]);
  q=p;
 }
 return d;
}
// Move each strand to its neighbour. The last frame is a permutation
// of the first, so the mesh can circulate without a jump at the seam.
function art(still=false){
 let a='<defs><linearGradient id="thread" gradientUnits="userSpaceOnUse" x1="795" x2="899"><stop stop-color="#df421b"/><stop offset="1" stop-color="#096354"/></linearGradient></defs>';
 function strand(d,to,w,opacity,speed){
  const motion=still?'':'<animate attributeName="d" to="'+to+'" dur="'+speed+'s" repeatCount="indefinite"/>';
  return '<path fill="none" stroke="url(#thread)" stroke-width="'+w+'" opacity="'+opacity+'" d="'+d+'">'+motion+'</path>\n';
 }
 const warp=j=>trace(0,tau,174,t=>ribbon(t,j*tau/42))+'Z';
 for(let j=0;j<42;j++)a+=strand(warp(j),warp(j+1),1.06,.68,1.1);
 const weft=j=>trace(0,tau,36,u=>ribbon(j*tau/72,u))+'Z';
 for(let j=0;j<72;j++)a+=strand(weft(j),weft(j+1),.87,.43,.45);
 return a;
}
function banner(lang,A){
 const l=labels[lang],en=lang==='en';
 let a='<g transform="translate(48 14) scale(.945)">'+A+'</g>'+logo(78,67,1.05)+line('M119 67h33','#658678',1.4);
 a+=letter(166,74,l[0],en?21:19,500,ink,family)+letter(483,74,'v3.6',19,500,brick,mono,'text-anchor="end"');
 a+=letter(45,230,'Lemvo<tspan fill="'+red+'">.</tspan>',148,400,ink,serif,'letter-spacing="-10"');
 let z={en:42,zh:51,ja:46,ko:46}[lang];
 for(let i=0;i<2;i++)a+=letter(57,311+i*60,l[i+1],z,700,i?red:ink,family,'letter-spacing="'+(en?-1.5:-1.9)+'"');
 a+=line('M59 413H466','#bbc6be',1.5)+line('M62 441l9 8-9 8m14 0h12',red,3,'stroke-linecap="round" stroke-linejoin="round"')+letter(104,458,'Claude Code',23,500)+letter(251,458,'/',23,400,'#76938a',mono)+letter(282,458,'Codex CLI',23,500);
 a+=line('M683 153l-61 -97h-42',red,1.25)+circ(683,153,4.5,red,'stroke="'+cream+'" stroke-width="1.8"');
 a+=letter(583,43,'01',17,700,red,mono)+letter(615,43,l[3],17,600);
 a+=line('M1024 366l48 78h47',spruce,1.25)+circ(1024,366,4.5,spruce,'stroke="'+cream+'" stroke-width="1.8"');
 a+=letter(970,471,'02',17,700,spruce,mono)+letter(1002,471,l[4],17,600);
 return svg(1200,510,'Lemvo · '+l.slice(1,3).join(' '),a);
}


const surface=art(),still=art(true);
for(const k of Object.keys(labels)){
 fs.writeFileSync(path.join(dir,'lemvo-'+k+'.svg'),banner(k,surface));
 fs.writeFileSync(path.join(dir,'lemvo-'+k+'-still.svg'),banner(k,still));
}
// The same measurement file drives both the table and the chart.
const data=JSON.parse(fs.readFileSync(path.join(root,'demonstration/example/results.json'),'utf8'));
const dev=data.development,tst=data.official_test;
const sigmas=Object.keys(dev.inner_by_blur_sigma);
function chart(k){
 const l=labels[k],six=tst.baseline.errors-tst.final_multiscale.errors;
 if(six!==63)throw Error('Refresh localized captions for the new run');
 const px=[121,365,609], py=y=>n(125+(1-y)*1880);
 const cols=[red,spruce],pts=[dev.inner_by_blur_sigma,dev.final_by_blur_sigma];
 let s=letter(44,55,l[7],29,600)+line('M747 34V402',hair,1.3);
 for(let i=0;i<2;i++){
  const x=i?399:120;
  s+=line('M'+(x-33)+' 91h55',cols[i],3.5,i?'':'stroke-dasharray="9 4"');
  s+=i?circ(x-5,91,6,cols[i]):'<rect x="'+(x-11)+'" y="85" width="12" height="12" fill="'+cols[i]+'"/>';
  s+=letter(x+36,99,l[i+5],21,500);
 }
 for(let i=0;i<3;i++){
  let y=py(1-i*.05);
  s+=line('M100 '+y+'H696','#c0c8bd',1.1,'stroke-dasharray="4 7"');
  s+=letter(85,y+6,(100-5*i)+'%',18,400,'#4d655d',mono,'text-anchor="end"');
  s+=letter(px[i],360,'σ = '+sigmas[i],21,500,ink,family,'text-anchor="middle"');
 }
 for(let j=0;j<2;j++){
  let row=sigmas.map((x,i)=>[px[i],py(pts[j][x].accuracy)]);
  s+=line('M'+row.map(p=>p.join(' ')).join('L'),cols[j],4.2,j?'':'stroke-dasharray="10 7"');
  row.forEach(([x,y],i)=>{
   const acc=(100*pts[j][sigmas[i]].accuracy).toFixed(2)+'%';
   s+=j?circ(x,y,8,cols[j],'stroke="'+cream+'" stroke-width="2.6"'):'<rect x="'+(x-7.5)+'" y="'+n(y-7.5)+'" width="15" height="15" rx="2" stroke="'+cream+'" stroke-width="2.6" fill="'+cols[j]+'"/>';
   let dx=i===0?15:i===1?-17:16,dy=i===0?(j?34:-13):i===1?(j?33:-15):(j?-16:34);
   s+=letter(x+dx,y+dy,acc,21,600,cols[j],mono,'text-anchor="'+(i===0?'start':i===1?'middle':'middle')+'" stroke="'+cream+'" stroke-width="5" paint-order="stroke"');
  });
 }
 const a=tst.baseline,b=tst.final_multiscale;
 s+=letter(798,55,l[8],29,600)+letter(798,98,'n = '+data.split.official_test_rows+'   /   σ = '+tst.blur_sigma,20,500,'#48635c',mono);
 for(let i=0;i<2;i++){
  const t=i?b:a,y=165+83*i;
  s+=letter(798,y,l[9+i],22,500,ink)+letter(1148,y,t.errors,27,600,i?spruce:ink,mono,'text-anchor="end"');
  s+=line('M798 '+(y+24)+'h350','#dfe3d9',12)+line('M798 '+(y+24)+'h'+n(350*t.errors/a.errors),i?spruce:'#96a9a0',12);
 }
 s+=letter(797,353,l[11],k==='en'?42:k==='ja'?37:44,700,spruce,family,'letter-spacing="-1.5"');
 s+=letter(46,407,'UCI  /  OPTICAL DIGITS    +    RBF-SVM',17,500,'#49635b',mono,'letter-spacing=".7"');
 s+=letter(798,407,l[12],21,600,brick)+line('M1121 404l17-17m-17 0h17v17',red,2.8);
 return svg(1200,450,l[7]+' · '+l[8]+' · '+l[11],s);
}
for(const k of Object.keys(labels))fs.writeFileSync(path.join(dir,'digits-'+k+'.svg'),chart(k));

function terminal(name,shade,flip){
 let a=dots('grid')+'<rect x="540" y="20" width="620" height="330" fill="url(#grid)"/>';
 a+=logo(78,64,1.02)+line('M119 64h42','#6f8b80',1.3)+letter(186,71,'v3.6',21,600,shade,mono);
 a+=letter(48,216,'Lemvo<tspan fill="'+shade+'">.</tspan>',147,400,ink,serif,'letter-spacing="-10"');
 a+=line('M64 267l17 15-17 15m24 0h22',shade,5,'stroke-linecap="round" stroke-linejoin="round"')+letter(143,301,name,48,600,ink,family,'letter-spacing="-1.6"');
 for(let x of [539,1150])for(let y of [42,321])a+=plus(x,y);
 a+=line('M495 185H1170','#8faca0',1.2,'stroke-dasharray="3 6"');
 function wave(t,u){
  const dx=290*t;
  const bulge=Math.pow(cos(t*PI*.5),.75);
  const theta=t*PI*1.1+u+.65;
  return [843+dx+bulge*(25*sin(theta)+25*cos(u)),188+flip*bulge*(89*sin(t*5+u*.66)+56*cos(t*5-u+1))+20*t];
 }
 for(let j=0;j<=84;j++){
  const u=(j/84-.5)*4.8;
  a+=line(trace(-1,1,84,t=>wave(t,u)),shade,j%12?.98:1.8,'opacity="'+(j%12?.63:1)+'"');
  if(j%6===0){
   const [x,y]=wave(sin(2.75*j)*.69,u);
   a+=circ(n(x),n(y),3.9,shade,'stroke="'+cream+'" stroke-width="1.25"');
  }
 }
 for(let t of [-1,1]){
  const [x,y]=wave(t,0);
  a+=circ(n(x),n(y),11,cream,'stroke="'+ink+'" stroke-width="1.5"')+circ(n(x),n(y),6,shade);
 }
 return svg(1200,368,'Lemvo · '+name,a);
}
for(const [engine,name,shade,flip] of [['claude','Claude Code',red,1],['codex','Codex CLI',spruce,-1]]){
 fs.writeFileSync(path.join(dir,'lemvo-'+engine+'.svg'),terminal(name,shade,flip));
}
