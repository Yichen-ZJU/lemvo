window.lemvoWeave=function(){
const {sin,cos,hypot,PI}=Math,tau=2*PI;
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
return art();
};
