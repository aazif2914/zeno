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
  const bands=[0,0,0,0,0];
  const bandPhase=[0,1.7,3.9,5.8,8.2];
  const arcs=[]; let nextArc=0;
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

  // Stable samples let the moving filaments read as one continuous surface.
  const segments=smallCPU?128:184;
  const path=Array.from({length:segments+1},(_,i)=>{
    const a=tau*i/segments;
    return {a,cos:Math.cos(a),sin:Math.sin(a)};
  });
  const grainCount=smallCPU?2800:5200;
  const grains=Array.from({length:grainCount},(_,i)=>{
    const y=1-2*(i+.5)/grainCount;
    const ring=Math.sqrt(1-y*y), a=i*goldenAngle;
    const seed=((i*71)%193)/193;
    return {x:ring*Math.cos(a),y,z:ring*Math.sin(a),seed,
      r:i%5===0?.38+.65*seed:.87+.25*seed};
  });
  const buckets=Array.from({length:8},()=>[]);
  const stars=Array.from({length:420},(_,i)=>({
    x:((i*137)%311)/311-.5, y:((i*59)%307)/307-.5, phase:i*goldenAngle,
    size:.38+((i*97)%89)/84
  }));

  function bloom(x,y,r,color,alpha) {
    const fill=ctx.createRadialGradient(x,y,0,x,y,r);
    fill.addColorStop(0,rgba(color,alpha));
    fill.addColorStop(.22,rgba(color,alpha*.46));
    fill.addColorStop(.55,rgba(color,alpha*.12));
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

  function atmosphere() {
    const fade=ctx.createLinearGradient(-width/2,0,width/2,0);
    for (const [at,amount] of [[0,0],[.16,.21],[.38,.85],[.62,.85],[.84,.21],[1,0]]) {
      fade.addColorStop(at,rgba(edge,amount));
    }
    ctx.fillStyle=fade;
    for(const star of stars) {
      const x=star.x*width+Math.sin(clock*.14+star.phase)*3;
      const y=star.y*height*.94+Math.cos(clock*.23+star.phase)*4;
      ctx.globalAlpha=.36+.27*Math.sin(star.phase+clock*.91);
      ctx.fillRect(x,y,star.size,star.size);
    }
    ctx.globalAlpha=1;
  }

  // Fold luminous strata around a dark interior. The depth of each band
  // changes its speed, refraction and response to the pointer.
  function corona(r) {
    const strength=ctx.globalAlpha;
    const rows=smallCPU?38:76;
    const t=rotation*1.42;
    const tint=ctx.createLinearGradient(-r*.8,-r*.68,r*.72,r*.86);
    tint.addColorStop(0,rgba(white,.92));
    tint.addColorStop(.18,rgba(edge,1));
    tint.addColorStop(.5,rgba(shade,.91));
    tint.addColorStop(.76,rgba([176,126,255],.92));
    tint.addColorStop(1,rgba(edge,1));
    ctx.strokeStyle=tint;
    const field=path.map(({a,cos,sin})=>{
      const dx=px/r-cos*.84,dy=py/r-sin*.84;
      const touch=pull/(1+(dx*dx+dy*dy)*6);
      const drift=.067*Math.sin(3*a+t)+.046*Math.sin(5*a-t*.69+py*.003*pull);
      const ridge=Math.sin(a*2-t*.67+px*.004*pull);
      const crest=.053*Math.cos(a*7+t*1.2)+.019*Math.cos(a*13-t);
      return {cos,sin,drift,ridge,crest,touch,phase:4*a+t+drift*7,dx,dy};
    });
    for(let i=0;i<rows;i++){
      const u=i/(rows-1), k=u*2-1;
      const density=Math.pow(Math.abs(k),4);
      const bandGlow=bands[k<-.33?0:k<0?1:k<.33?2:k<.66?3:4];
      ctx.globalAlpha=strength*(.052+.12*density)*(1+energy*.48+bandGlow*.35);
      ctx.lineWidth=r*(.0035+.003*density);
      ctx.beginPath();
      for(const f of field){
        const fold=Math.sin(f.phase+k*3.9+f.ridge*2.4+twist);
        const d=.765+.174*k+f.drift*(1-k*.52)+fold*(.084+.052*energy)
          +f.crest*(.52+energy)+.075*f.ridge*k+.021*Math.sin(f.phase*3-k*6);
        const pullLocal=f.touch*(.27+.12*fold);
        ctx.lineTo(r*(f.cos*d+f.dx*pullLocal),r*(f.sin*d+f.dy*pullLocal));
      }
      ctx.closePath();
      ctx.stroke();
      if(i%5===0){
        ctx.globalAlpha=.037;
        ctx.lineWidth=r*.047;
        ctx.stroke();
      }
    }
    ctx.globalAlpha=1;
    for(let i=0;i<3;i++){
      const a=t*.41+i*tau/3;
      const x=Math.cos(a)*r*.81,y=Math.sin(a)*r*.81;
      bloom(x,y,r*.48,i===1?shade:edge,.48);
    }
  }

  function shell(r) {
    const spin=rotation+px/r*.24*pull;
    const yawCos=Math.cos(spin), yawSin=Math.sin(spin);
    const pitch=.31+Math.sin(rotation*.72)*.21+py/r*.24*pull;
    const cp=Math.cos(pitch),sp=Math.sin(pitch);
    for(const bucket of buckets)bucket.length=0;
    for(const grain of grains){
      const x=grain.x*yawCos-grain.z*yawSin;
      const z=grain.x*yawSin+grain.z*yawCos;
      const y=grain.y*cp-z*sp, depth=z*cp+grain.y*sp;
      const ripple=Math.sin(5*x+4*depth-rotation*2.1)*Math.cos(5*y+rotation*3);
      const distance=r*(grain.r+ripple*(.065+twist*.08+energy*.12+bands[0]*.10));
      const dx=px-x*distance,dy=py-y*distance;
      const near=pull/(1+(dx*dx+dy*dy)/(r*r*.094));
      const force=near*(.22+grain.seed*.59);
      const front=clamp((depth+1)*.5);
      const shine=clamp(front*.48+grain.seed*.27+.13*(ripple+1)+near*.74);
      const size=.26+shine*.76+near*1.64+(grain.seed>.97?.88:0);
      const level=Math.min(3,Math.floor(shine*4));
      buckets[level+(grain.seed>.73?4:0)].push(x*distance+dx*force,y*distance+dy*force,size);
    }
    for(let j=0;j<buckets.length;j++){
      const particles=buckets[j];
      ctx.beginPath();
      for(let k=0;k<particles.length;k+=3){
        ctx.rect(particles[k],particles[k+1],particles[k+2],particles[k+2]);
      }
      ctx.fillStyle=rgba(j<4?edge:white,.1+(j%4)*.20+energy*.1);
      ctx.fill();
    }
  }

  // Project rippling bands on a rotating sphere. The near and far
  // meridians move at different rates so folds pass behind one another.
  function silk(r) {
    const count=smallCPU?48:76;
    const turn=rotation*1.35;
    const pitch=.46*Math.sin(turn*.69)+py/r*pull*.55;
    const cp=Math.cos(pitch),sp=Math.sin(pitch);
    const spectrum=ctx.createLinearGradient(-r,-r*.26,r,r*.4);
    [edge,white,edge,shade,edge,white].forEach((color,i)=>spectrum.addColorStop(i/5,rgba(color,1)));
    ctx.save();
    ctx.rotate(-.46+.18*Math.sin(turn*.74)+px/r*pull*.28);
    ctx.strokeStyle=spectrum;
    const amplitude=.27+energy*.14+twist*.08;
    for(let i=0;i<count;i++){
      const v=i/(count-1), angle=(v-.5)*Math.PI;
      const y=Math.sin(angle), ring=Math.cos(angle);
      const drift=turn+v*5;
      ctx.beginPath();
      for(const {a,cos,sin} of path){
        const f=Math.sin(a*2+drift)+.43*Math.sin(a*3-turn*1.4+v*8);
        const phi=angle+amplitude*ring*f+.066*Math.sin(a*5+turn*2+y*6)*ring;
        const rad=(.91+.06*Math.cos(a*3-turn+v*9)+.035*Math.sin(a*6+drift))*r;
        const horizontal=Math.cos(phi)*rad;
        const x=cos*horizontal,z=sin*horizontal;
        const projected=Math.sin(phi)*rad*cp+z*sp;
        const dx=px-x,dy=py-projected;
        const k=pull*.26/(1+(dx*dx+dy*dy)/(r*r*.12));
        ctx.lineTo(x+dx*k,projected+dy*k);
      }
      const ridge=Math.pow(.5+.5*Math.sin(29*v+turn*1.2),6);
      ctx.globalAlpha=(.091+ridge*.43+energy*.064)*(.45+.55*ring);
      ctx.lineWidth=(i%9===0?1.3:.64);
      ctx.stroke();
    }
    ctx.restore();
  }

  // Fine registration marks stay still while the signal moves over them.
  function dial(r,state){
    ctx.save();
    const t=rotation*.35;
    for(let k=0;k<4;k++){
      const a=k*tau/4;
      arc(r*1.19,a-.56,1.12,edge,.2,.7);
      arc(r*1.24,a+t,.28,edge,.56,1.15);
      arc(r*1.24,a+t,.019,white,.93,3);
    }
    for(let i=0;i<240;i++){
      const a=i*tau/180;
      const peak=Math.max(energy,bands[Math.floor(a/tau*5)%5]||0)*(.5+.5*Math.cos(a*16-clock*8))*9;
      const long=i%15===0;
      const len=long?8:i%3===0?4:2;
      ctx.fillStyle=rgba(edge,(long?.72:i%3===0?.4:.18)+peak*.05);
      ctx.fillRect(-.5,r*1.145,1,len+peak);
      ctx.rotate(tau/240);
    }
    if(state==='listening' || state==='speaking'){
      const direction=state==='listening'?-1:1;
      const center=Math.PI*.5;
      for(let i=0;i<25;i++){
        const offset=(i-12)/12;
        const a=center+offset*.52;
        const band=bands[i%5]||0;
        const harmonic=.55+.45*Math.sin(clock*7+i*.6);
        const meter=(1-offset*offset)*Math.max(energy*.55,band)*harmonic*(.62+.38*Math.cos(i*.81-clock*direction*9));
        ctx.beginPath();
        ctx.moveTo(Math.cos(a)*r*1.275,Math.sin(a)*r*1.275);
        const span=r*(1.282+meter*.095);
        ctx.lineTo(Math.cos(a)*span,Math.sin(a)*span);
        ctx.strokeStyle=rgba(edge,.19+meter*.65);
        ctx.lineWidth=1.15;
        ctx.stroke();
      }
    }
    if(state==='thinking'){
      for(let i=0;i<16;i++)arc(r*1.09,rotation*3-i*.046,.047,white,.62-i*.037,2);
    }
    ctx.restore();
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
    radius=Math.min(width*(width>800?.30:.42),height*.44,560);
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
    atmosphere();
    const r=radius*(1.025+energy*direction*.049+.022*Math.sin(clock*1.72));

    const elapsed=(now-feedbackAt)/1200;
    if(feedbackColor && elapsed<1 && !reduced){
      arc(radius*(1.21+elapsed*.18),0,tau,feedbackColor,1-elapsed,2.5);
      bloom(0,0,radius*.9,feedbackColor,(1-elapsed)*.55);
    }
    dial(radius,state);
    ctx.save();
    ctx.translate(px*pull*.055,py*pull*.055);
    bloom(0,0,r*1.6,shade,.25);
    const rim=ctx.createRadialGradient(0,0,0,0,0,r*1.1);
    rim.addColorStop(0,rgba(shade,.035));
    rim.addColorStop(.53,rgba(shade,.066));
    rim.addColorStop(.83,rgba(edge,.12));
    rim.addColorStop(.89,rgba(edge,.16));
    rim.addColorStop(1,rgba(edge,0));
    ctx.fillStyle=rim;
    ctx.fillRect(-r*1.1,-r*1.1,r*2.2,r*2.2);
    // Moving light grazes the shell and leans toward the pointer.
    const light=rotation*.58-2.24;
    const lx=Math.cos(light)*r*.74+px*pull*.16;
    const ly=Math.sin(light)*r*.74+py*pull*.16;
    bloom(lx,ly,r*.66,edge,.46);
    bloom(-lx,-ly,r*.84,shade,.61);
    bloom(0,0,r*.5,edge,.10+bands[0]*.30);
    corona(r);
    silk(r);
    // A second, narrower current wraps the front of the shell.
    ctx.save();
    ctx.rotate(1.08+.3*Math.cos(rotation*.87));
    ctx.scale(-1,.74+energy*.13);
    ctx.globalAlpha=.58;
    corona(.82*r);
    ctx.restore();
    shell(r);
    // Electric arcs crackle between surface points at high energy (thinking / loud voice).
    if(!reduced && (state==='thinking' || energy>.45) && clock>nextArc){
      nextArc=clock+.5+Math.random()*.9;
      const a1=Math.random()*tau, a2=a1+.6+Math.random()*1.4;
      const pts=[];
      for(let k=0;k<=4;k++){
        const t=k/4, ang=a1+(a2-a1)*t;
        const jitter=(k>0&&k<4)?(Math.random()-.5)*r*.16:0;
        pts.push([Math.cos(ang)*(r*.92+jitter),Math.sin(ang)*(r*.92+jitter*.5)]);
      }
      arcs.push({pts,start:clock});
      if(arcs.length>3)arcs.shift();
    }
    for(let i=arcs.length-1;i>=0;i--){
      const arcItem=arcs[i], age=clock-arcItem.start;
      if(age>.3){arcs.splice(i,1);continue;}
      ctx.beginPath();
      arcItem.pts.forEach(([x,y],idx)=> idx?ctx.lineTo(x,y):ctx.moveTo(x,y));
      ctx.strokeStyle=rgba(white,(1-age/.3)*.5);
      ctx.lineWidth=1.1;
      ctx.stroke();
    }
    const cx=px*pull*.29,cy=py*pull*.29;
    bloom(cx,cy,r*.5,edge,.17+energy*.42);
    if(pull>.01)bloom(cx,cy,r*.1,white,pull*.6);
    ctx.restore();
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
