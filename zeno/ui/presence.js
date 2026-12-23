(() => {
  const canvas = document.getElementById('presence-core');
  const ctx = canvas?.getContext('2d');
  if (!ctx) return;
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const tau = Math.PI * 2;
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  const smallCPU = (navigator.hardwareConcurrency || 4) <= 4;
  const themes = {
    online:    {edge:[44,232,255], shade:[25,88,255], speed:.24, twist:.08},
    listening: {edge:[73,255,202], shade:[16,156,246], speed:.36, twist:.18},
    thinking:  {edge:[162,153,255], shade:[71,96,255], speed:1.08, twist:.58},
    speaking:  {edge:[100,239,255], shade:[91,129,255], speed:.56, twist:.24},
    offline:   {edge:[107,132,151], shade:[58,84,107], speed:0, twist:0}
  };
  const mix = (a,b,k) => a + (b-a)*k;
  const clamp = n => Math.max(0, Math.min(1, n));
  const rgba = (color,opacity) => 'rgba(' + color.join(',') + ',' + clamp(opacity) + ')';
  const edge = [...themes.online.edge], shade = [...themes.online.shade];
  const white = [206,250,255];
  const pointer = {x:0,y:0,inside:false};
  let px=0, py=0, pull=0, clock=0, rotation=0, twist=0, energy=0, previousEnergy=0;
  let width, height, radius, previous, lastState, lastRatio, lastReduced, lastPulse=-1;
  const waves = [];
  let feedbackAt=-5, feedbackColor;
  document.addEventListener('zeno-outcome',event=>{
    if(motion.matches)return;
    feedbackColor=({failed:[255,103,93],done:[74,255,200],partial:[255,185,88],
      waiting_approval:[255,185,88]})[event.detail];
    feedbackAt=performance.now();
  });

  // Pointer coordinates stay in the canvas. No global hook or desktop cursor control.
  function point(event) {
    const box=canvas.getBoundingClientRect();
    pointer.x=event.clientX-box.left-box.width*.5;
    pointer.y=event.clientY-box.top-box.height*.50;
    pointer.inside=true;
  }
  canvas.addEventListener('pointermove',point);
  canvas.addEventListener('pointerdown',event=>{
    point(event);
    if (motion.matches || event.button!==0) return;
    waves.push({start:clock, x:pointer.x, y:pointer.y, power:.93, inward:false});
    if (waves.length>6) waves.shift();
  });
  const release=()=>{pointer.inside=false;};
  canvas.addEventListener('pointerleave',release);
  canvas.addEventListener('pointercancel',release);
  canvas.addEventListener('pointerup',event=>{if(event.pointerType!=='mouse')release();});
  window.addEventListener('blur',release);

  const segments=smallCPU?76:112;
  const circle=Array.from({length:segments+1},(_,i)=>{
    const a=tau*i/segments;
    return {a,c:Math.cos(a),s:Math.sin(a)};
  });
  const count=smallCPU?720:1350;
  const particles=Array.from({length:count},(_,i)=>{
    const y=1-2*(i+.5)/count, rim=Math.sqrt(1-y*y), a=i*goldenAngle;
    return {x:rim*Math.cos(a),y,z:rim*Math.sin(a),seed:(i*71%193)/193};
  });
  const dust=Array.from({length:76},(_,i)=>({
    angle:i*goldenAngle, distance:1.16+(i*67%79)/89, size:.45+(i*31%29)/26
  }));
  

  function bloom(x,y,r,color,alpha) {
    const fill=ctx.createRadialGradient(x,y,0,x,y,r);
    fill.addColorStop(0,rgba(color,alpha));
    fill.addColorStop(.35,rgba(color,alpha*.25));
    fill.addColorStop(1,rgba(color,0));
    ctx.fillStyle=fill;
    ctx.fillRect(x-r,y-r,2*r,2*r);
  }

  function arc(r,start,length,color,alpha,weight) {
    ctx.beginPath();
    ctx.arc(0,0,r,start,start+length);
    ctx.strokeStyle=rgba(color,alpha);
    ctx.lineWidth=weight;
    ctx.stroke();
  }

  function field(r,state) {
    bloom(0,0,r*2.2,shade,.16+energy*.11);
    ctx.fillStyle=rgba(edge,.65);
    for(const star of dust){
      const a=star.angle+rotation*.1;
      const orbit=r*star.distance*(1+.04*Math.sin(clock+star.angle));
      ctx.globalAlpha=.28+.24*Math.sin(clock*.7+star.angle);
      ctx.fillRect(Math.cos(a)*orbit,Math.sin(a)*orbit*.74,star.size,star.size);
    }
    ctx.globalAlpha=1;
    const turn=rotation*.7;
    ctx.save();
    ctx.rotate(-.32+px/r*pull*.12);
    ctx.scale(1,.46+energy*.13);
    arc(r*1.39,0,tau,edge,.16,.9);
    arc(r*1.46,turn,1.38,edge,.48,1.1);
    arc(r*1.46,turn+Math.PI,1.38,edge,.48,1.1);
    arc(r*1.46,turn+1.36,.025,white,.88,3);
    ctx.restore();
    if(state==='thinking')arc(r*1.12,rotation*2.6,.67,white,.74,1.7);
  }

  function sphere(r,state) {
    const x=px/r*pull,y=py/r*pull;
    const lift=energy*(state==='listening'?-.035:.067);
    const radius=r*(1+lift);
    const surface=(a,latitude)=>{
      const spread=Math.cos(latitude);
      const beat=(.035+energy*.065)*Math.sin(a*5-latitude*4-rotation*3);
      return radius*(1+spread*(beat+.045*Math.sin(a*3+latitude*5+rotation*2))+
        pull*.047*Math.cos(a-Math.atan2(y,x)));
    };
    const shell=[];
    ctx.beginPath();
    for(const {a,c,s} of circle){
      const d=surface(a,0);
      shell.push(d);
      ctx.lineTo(c*d,s*d);
    }
    ctx.closePath();
    ctx.save();
    ctx.clip();
    ctx.globalCompositeOperation='source-over';
    const glass=ctx.createRadialGradient(-r*.35+x*r*.13,-r*.37+y*r*.13,r*.04,0,0,r*1.1);
    glass.addColorStop(0,'#183f59');
    glass.addColorStop(.48,'#0a1c36');
    glass.addColorStop(.76,'#060c20');
    glass.addColorStop(1,rgba(shade,.8));
    ctx.fillStyle=glass;
    ctx.fillRect(-r*1.2,-r*1.2,r*2.4,r*2.4);
    ctx.globalCompositeOperation='lighter';
    bloom(-r*.56+x*r*.22,-r*.46+y*r*.22,r*.77,edge,.40+energy*.18);
    bloom(r*.48+x*r*.20,r*.55+y*r*.2,r*.87,shade,.48);

    const spectrum=ctx.createLinearGradient(-r,-r,r,r);
    spectrum.addColorStop(0,rgba(edge,.23));
    spectrum.addColorStop(.38,rgba(white,.85));
    spectrum.addColorStop(.62,rgba(edge,.63));
    spectrum.addColorStop(1,rgba(shade,.44));
    ctx.strokeStyle=spectrum;
    const rows=smallCPU?23:35;
    for(let i=0;i<rows;i++){
      const v=(i/(rows-1)-.5)*2;
      const curve=Math.sqrt(1-v*v);
      ctx.beginPath();
      for(let k=0;k<circle.length/2;k++){
        const a=Math.PI*k/(circle.length/2-1);
        const t=Math.cos(a), z=Math.sin(a)*curve;
        const wave=Math.sin(t*5+v*4+rotation*4);
        const xx=t*curve, yy=v+z*(.16+.15*y)+wave*z*(.15+energy*.12);
        ctx.lineTo(r*(xx+yy*.24+x*z*.12),r*(yy-xx*.24+y*z*.09));
      }
      ctx.globalAlpha=.15+Math.pow(.5+.5*Math.sin(i*1.42-rotation*3),5)*.57+energy*.13;
      ctx.lineWidth=i%6===0?1.6:.8;
      ctx.stroke();
    }
    const yaw=rotation+x*.27, cp=Math.cos(yaw),sp=Math.sin(yaw);
    for(let pass=0;pass<3;pass++){
      ctx.beginPath();
      for(const p of particles){
        const z=p.x*sp+p.z*cp;
        if(z<-.2 || Math.min(2,Math.floor(p.seed*3))!==pass)continue;
        const rim=1+.043*Math.sin(z*8-p.y*5+clock*1.3);
        const size=.62+p.seed*.95;
        ctx.rect((p.x*cp-p.z*sp)*r*rim+x*r*z*.09,p.y*r*rim+y*r*z*.07,size,size);
      }
      ctx.fillStyle=rgba(pass===2?white:edge,[.17,.34,.56][pass]);
      ctx.globalAlpha=1;
      ctx.fill();
    }
    bloom(x*r*.38,y*r*.38,r*.29,white,pull*.30+energy*.22);
    ctx.restore();

    const seam=ctx.createLinearGradient(-r,-r,r,r);
    seam.addColorStop(0,rgba(white,.94));
    seam.addColorStop(.4,rgba(edge,.62));
    seam.addColorStop(.7,rgba(shade,.32));
    seam.addColorStop(1,rgba(edge,.83));
    ctx.beginPath();
    circle.forEach(({c,s},i)=>ctx.lineTo(c*shell[i],s*shell[i]));
    ctx.closePath();
    ctx.strokeStyle=seam;
    ctx.lineWidth=4+energy*3;
    ctx.globalAlpha=.22;
    ctx.stroke();
    ctx.lineWidth=1.15;
    ctx.globalAlpha=1;
    ctx.stroke();
  }

  function audioTrace(r,state){
    if(state!=='listening' && state!=='speaking')return;
    ctx.beginPath();
    const direction=state==='listening'?-1:1;
    for(let i=0;i<=64;i++){
      const x=i/64*2-1;
      const envelope=Math.pow(Math.max(0,1-x*x),2);
      const wave=Math.sin(x*19+direction*clock*10)+Math.sin(x*31-clock*6)*.35;
      ctx.lineTo(x*r*1.42,r*(1.14+wave*envelope*energy*.21));
    }
    ctx.strokeStyle=rgba(edge,.27+energy*.56);
    ctx.lineWidth=1.15+energy;
    ctx.stroke();
  }

  function draw(now) {
    requestAnimationFrame(draw);
    if(document.hidden || activeView!=='home' || now-previous<(smallCPU?32:23))return;
    const state=document.body.dataset.state||'offline';
    const reduced=motion.matches;
    const ratio=Math.min(smallCPU?1.25:1.65,devicePixelRatio||1);
    if(reduced && lastReduced && state===lastState && canvas.clientWidth===width &&
       canvas.clientHeight===height && lastRatio===ratio)return;
    width=canvas.clientWidth;
    height=canvas.clientHeight;
    if(!width || !height)return;
    const dt=previous===undefined ? .033 : Math.min(.07,(now-previous)/1000);
    const changed=state!==lastState;
    const smooth=reduced || !previous?1:1-Math.exp(-dt*7);
    previous=now;
    lastState=state;
    lastReduced=reduced;
    lastRatio=ratio;
    const theme=themes[state]||themes.offline;
    for(let i=0;i<3;i++){
      edge[i]=mix(edge[i],theme.edge[i],smooth);
      shade[i]=mix(shade[i],theme.shade[i],smooth);
    }
    const direction=state==='listening'?-1:state==='speaking'?1:0;
    const level=Number(direction<0?presenceStream.level:presenceStream.speech_level);
    const target=!reduced && direction && Number.isFinite(level)?Math.sqrt(clamp((level-.005)*6)):0;
    energy=mix(energy,target,reduced?1:1-Math.exp(-dt*(target>energy?21:6)));
    twist=mix(twist,theme.twist,smooth);
    if(!reduced) {
      clock+=dt;
      rotation+=dt*(theme.speed+energy*.29);
    }
    radius=Math.min(width*(width>800?.238:.35),height*.39,470);
    const attraction=pointer.inside&&!reduced?clamp(2-Math.hypot(pointer.x,pointer.y)/radius):0;
    pull=mix(pull,attraction,smooth);
    px=mix(px,pointer.x,smooth);
    py=mix(py,pointer.y,smooth);
    if(changed||reduced)waves.length=0;
    if(direction && !reduced && (changed || (clock-lastPulse>.21 && energy>previousEnergy+.035 && energy>.2))){
      waves.push({start:clock,x:0,y:0,power:Math.max(.39,energy),inward:direction<0});
      lastPulse=clock;
    }
    previousEnergy=energy;
    while(waves.length && clock-waves[0].start>1)waves.shift();
    const w=Math.round(width*ratio),h=Math.round(height*ratio);
    if(canvas.width!==w || canvas.height!==h){canvas.width=w;canvas.height=h;}
    ctx.setTransform(ratio,0,0,ratio,w*.5,h*.50);
    ctx.clearRect(-width,-height,width*2,height*2);
    ctx.save();
    ctx.globalCompositeOperation='lighter';
    const r=radius*(1+.017*Math.sin(clock*1.72));
    field(r,state);
    const elapsed=(now-feedbackAt)/1200;
    if(feedbackColor && elapsed<1 && !reduced){
      arc(radius*(1.07+elapsed*.23),0,tau,feedbackColor,1-elapsed,2);
    }
    ctx.save();
    ctx.translate(px*pull*.06,py*pull*.06);
    sphere(r,state);
    ctx.restore();
    audioTrace(r,state);
    if(pull>.01)bloom(px,py,r*.29,edge,pull*.49);
    for(const wave of waves){
      const age=clock-wave.start;
      ctx.save();
      ctx.translate(wave.x,wave.y);
      const distance=(wave.inward?1.31-age: .08+age*1.34)*r;
      arc(distance,0,tau,edge,wave.power*(1-age)*.6,1.3);
      arc(distance+4,0,tau,edge,wave.power*(1-age)*.22,.6);
      ctx.restore();
    }
    ctx.restore();
  }
  requestAnimationFrame(draw);
})();
