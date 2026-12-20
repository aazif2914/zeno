const interactionControls = {
  'ops-only':'local_only', 'ops-local':'prefer_ollama', 'ops-early':'early_speech',
  'ops-suggest':'suggestions', 'ops-quiet':'quiet_nights', 'ops-routines':'learn_routines',
  'ops-adaptive':'adaptive_context'
};
let opsLoading=false, opsSaving=false;
const routes={gemini:'Gemini',claude:'Claude',openai:'OpenAI',groq:'Groq',deepseek:'DeepSeek',
  openrouter:'OpenRouter',nvidia:'NVIDIA',opencode:'OpenCode API',custom:'Custom API',
  'opencode-desktop':'OpenCode Desktop','opencode-local':'OpenCode service','ollama-local':'Ollama offline'};
const routeName=key=>routes[key]||key;
function paintOps(data){
  const {routing,ollama,voice,host,interaction}=data;
  const answered=routing.activity.find(item=>item.outcome==='answered'||item.outcome==='partial');
  $('ops-current').textContent=answered?`${routeName(answered.route)} · ${(answered.ms/1000).toFixed(1)} s total`:'Waiting for the first reply.';
  $('ops-model').textContent=answered?.model||'—';
  const paused=Object.entries(routing.cooldowns);
  const order=node('p','ops-order',interaction.local_only?'Automatic chat uses only Ollama':interaction.prefer_ollama?
    'Everyday chat: Ollama → API or OpenCode':'Everyday chat: API → OpenCode → Ollama');
  $('ops-routes').replaceChildren(order);
  if(!paused.length)$('ops-routes').append(node('p','muted','No active cooldowns'));
  for(const [key,seconds] of paused){
    const row=node('p','ops-paused');row.append(node('span','',routeName(key)),node('strong','',`Cooldown · ${seconds}s`));
    $('ops-routes').append(row);
  }
  $('ops-activity').replaceChildren();
  for(const item of routing.activity){
    const row=node('div','ops-event');
    const mark=node('span','ops-event-state',item.outcome.replaceAll('_',' '));
    mark.dataset.outcome=item.outcome;
    row.append(node('time','',new Date(item.at*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})),
      node('span','ops-event-name',routeName(item.route)),mark,node('span','ops-ms',`${(item.ms/1000).toFixed(1)} s`));
    $('ops-activity').append(row);
  }
  if(!routing.activity.length)$('ops-activity').append(node('p','muted','No model requests in this session.'));
  $('ops-ollama').textContent=ollama.installed?`${ollama.model} · Ready`:ollama.running?'Ollama is running. Install the 0.8B model.':'Start Ollama on this PC to enable offline replies.';
  $('ops-install').hidden=ollama.installed;
  if(!opsSaving){
    for(const [id,key] of Object.entries(interactionControls))$(id).checked=interaction[key];
    if($('setting-adaptive'))$('setting-adaptive').checked=interaction.adaptive_context!==false;
    if($('setting-strict-docs'))$('setting-strict-docs').checked=!!interaction.strict_docs;
    if($('setting-sound-cues'))$('setting-sound-cues').checked=!!interaction.sound_cues;
    $('ops-local').disabled=interaction.local_only;
  }
  $('ops-profile').textContent=`${voiceName(voice.profile)} · ${voice.phase||'idle'}`;
  const ram=host.memory?.used_pct;
  $('ops-ram').textContent=ram==null?'Unavailable':ram+'%';
  $('ops-disk').textContent=host.disk_free_gb==null?'Unavailable':host.disk_free_gb+' GB';
  $('ops-cpu').textContent=host.cpu_count??'Unavailable';
}
async function loadSystemConsole(){
  if(opsLoading)return;
  opsLoading=true;
  try{paintOps(await api('/api/system-console',undefined,8000));setError('ops-error');}
  catch(error){setError('ops-error',error.message);}
  finally{opsLoading=false;}
}
$('ops-refresh').addEventListener('click',loadSystemConsole);
for(const [id,key] of Object.entries(interactionControls)){
  $(id).addEventListener('change',async event=>{
    const input=event.currentTarget,wanted=input.checked;
    input.disabled=true;opsSaving=true;
    try{
      const result=await api('/api/system-console/settings',{[key]:wanted});
      input.checked=result.interaction[key];
      setError('ops-error');
    }catch(error){input.checked=!wanted;setError('ops-error',error.message);}
    finally{input.disabled=false;opsSaving=false;loadSystemConsole();}
  });
}
if($('setting-adaptive')){
  $('setting-adaptive').addEventListener('change',async event=>{
    const input=event.currentTarget,wanted=input.checked;
    input.disabled=true;opsSaving=true;
    try{
      const result=await api('/api/system-console/settings',{adaptive_context:wanted});
      input.checked=result.interaction.adaptive_context;
      if($('ops-adaptive'))$('ops-adaptive').checked=result.interaction.adaptive_context;
    }catch(error){input.checked=!wanted;notify(error.message);}
    finally{input.disabled=false;opsSaving=false;}
  });
}
for(const [sid,skey] of [['setting-strict-docs','strict_docs'],['setting-sound-cues','sound_cues']]){
  if($(sid)){
    $(sid).addEventListener('change',async event=>{
      const input=event.currentTarget,wanted=input.checked;
      input.disabled=true;opsSaving=true;
      try{
        const result=await api('/api/system-console/settings',{[skey]:wanted});
        input.checked=!!result.interaction[skey];
      }catch(error){input.checked=!wanted;notify(error.message);}
      finally{input.disabled=false;opsSaving=false;}
    });
  }
}
setInterval(()=>{if(activeView==='system'&&!document.hidden)loadSystemConsole();},4500);

const interruptOption=$('allow-interrupt');
const speakerButtons=Array.from(document.querySelectorAll('[data-speaker]'));
let speakerBusy=false;
async function speakerAction(action='status'){
  if(speakerBusy)return;
  speakerBusy=true;
  const label=$('speaker-result');
  const recording=['enroll','add','test','wake-test'].includes(action);
  if(action!=='status')label.textContent=action==='wake-test'?'Say “Hey Zeno, what time is it?” now. No command will run.':recording?'Speak naturally for five seconds, then pause.':'Working…';
  speakerButtons.forEach(b=>b.disabled=true);
  try{
    const data=await api('/api/speaker',{action},180000);
    const ready=data.engine.startsWith('faster-whisper');
    $('speaker-status').textContent=[data.engine,data.wake_detector?'Vosk wake detector':'Transcript wake detection',data.enrolled?'Voice filter on':data.model?'Ready to enroll':'No voice profile'].join(' · ');
    interruptOption.checked=data.interruptions;
    interruptOption.disabled=!ready&&!data.interruptions;
    for(const b of speakerButtons){
      const key=b.dataset.speaker;
      b.hidden=({install:data.model,recognizer:ready,'wake-test':!ready&&!data.wake_detector,add:!data.enrolled||!ready,enroll:!data.model||!ready,forget:!data.enrolled,test:!data.enrolled})[key];
    }
    const matchMessage={
      matched:'Voice matched.',
      different:'Voice did not match.',
      too_short:'Say a longer sentence so Zeno can check your voice.',
      unavailable:'Voice filter unavailable. Check the speaker model or enroll again.'
    }[data.voice_result]||'';
    if(action==='wake-test'){
      label.textContent=[data.wake?'Wake phrase heard.':'Wake phrase missed.',matchMessage].filter(Boolean).join(' ');
    }else if(action!=='status')label.textContent=action==='test'?matchMessage:
      action==='recognizer'?'Installed. Restart wake listening to switch engines.':'Done.';
  }catch(error){label.textContent=error.message;}
  finally{speakerBusy=false;speakerButtons.forEach(b=>b.disabled=false);}
}
speakerButtons.forEach(b=>b.addEventListener('click',()=>speakerAction(b.dataset.speaker)));
interruptOption.addEventListener('change',async()=>{
  interruptOption.disabled=true;
  try{await api('/api/system-console/settings',{interruptions:interruptOption.checked});}
  catch(error){$('speaker-result').textContent=error.message;interruptOption.checked=!interruptOption.checked;}
  finally{interruptOption.disabled=false;}
});
window.addEventListener('hashchange',()=>{if(location.hash==='#voice')speakerAction();});
if(location.hash==='#voice')speakerAction();
