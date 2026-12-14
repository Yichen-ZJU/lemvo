// The printed plate and the two travelling marks share this centre line.
(function(){
const {sin,cos,sqrt,PI}=Math, tau=2*PI;
function center(t) {
  const a=333*cos(t), b=154*sin(2*t)+13*sin(t);
  return [500+.961*a+.273*b,350-.273*a+.961*b,220*sin(t)];
}
window.loopPoint = center;
window.drawPlate = function drawPlate(el) {
  const g=el.getContext('2d'),scale=el.width/1000;
  g.setTransform(scale,0,0,scale,0,0);
  let seed=703267;
  function random(){seed=(1664525*seed+1013904223)>>>0;return seed/4294967296}
  function bell(){return random()+random()+random()+random()-2;}
  function surface(t,u,v=0){
    const [x,y,z]=center(t),[x1,y1]=center(t+.001);
    const d=Math.hypot(y1-y,x1-x);
    const ang=u+t*1+.87*sin(t*2)+.8;
    const r=(82-17*cos(t*4+.38)+14*sin(t*3-.22))*(1+v);
    const a=r*(cos(ang)+.16*cos(3*ang+t*3)),b=r*sin(ang);
    return [x+(y-y1)*a/d+.4*b,y+(x1-x)*a/d+.29*b,z+b];
  }
  const iron='#102f31',red='#ef461c',ember='#bc2e13',spruce='#12615a';
  function ink(t,k){return cos(t)<0 ? (k?ember:red) : (k?iron:spruce)}
  const grains=[],wires=[];
  // Fine contour lines and a fine-grained halftone in the same coordinate space.
  for(let j=0;j<230;j++){
    const u=tau*j/230,v=.035*bell();
    for(let i=0;i<48;i++){
      const t=tau*i/48;
      let a=[];
      for(let k=0;k<=12;k++)a.push(surface(t+tau*k/576,u,v));
      wires.push([a[6][2],a,ink(t+.05,j%5===0),j%11===0?.94:.53,j%11===0?.86:.47])
    }
  }
  for(let i=0;i<143000;i++){
    let t=random()*tau,u=random()*tau;
    let dust=i<23500, s=surface(t,u,bell()*(dust?.43:.085));
    let w=.45+random()**3*(dust?2.25:1.94);
    grains.push([s[2],s[0],s[1],w,ink(t,random()>.66),.32+random()*.65]);
  }
  const items=grains.concat(wires).sort((a,b)=>a[0]-b[0])
  for(let [z,x,y,w,c,alpha] of items){
    if(typeof x==='number'){
      g.fillStyle=c;g.globalAlpha=alpha;g.beginPath();g.arc(x,y,w/2,0,tau);g.fill()
    }else{
      g.lineWidth=w;g.globalAlpha=c;g.strokeStyle=y;g.beginPath();
      for(const p of x) g.lineTo(p[0],p[1]);
      g.stroke()
    }
  }
  g.globalAlpha=1;
}
})();