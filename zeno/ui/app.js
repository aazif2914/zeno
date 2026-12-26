'use strict';
const $ = id => document.getElementById(id);
const ZENO_TOKEN = (document.querySelector('meta[name="zeno-token"]') || {}).content || '';
const ICONS = {
  plus:'M12 5v14M5 12h14', home:'m3 10 9-7 9 7v10H3ZM9 20v-7h6v7',
  clip:'M20 11 11 20a5 5 0 0 1-7-7L14 3a3.5 3.5 0 0 1 5 5l-9 9a2 2 0 0 1-3-3l8-8',
  edit:'m3 21 4-1 13-13-3-3L4 17ZM15 6l3 3',
  trash:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7',
  chat:'M4 4h16v12H10l-6 4Z',
  inbox:'M4 4h16l2 11v5H2v-5ZM2 15h6l2 3h4l2-3h6',
  layers:'m3 7 9-5 9 5-9 5ZM3 12l9 5 9-5M3 17l9 5 9-5',
  flow:'M5 3v12a4 4 0 0 0 4 4h9M5 7h10a4 4 0 0 1 4 4v8M2 3h6M16 16l3 3 3-3',
  plug:'M8 2v5M16 2v5M5 7h14M7 7v5a5 5 0 0 0 10 0V7M12 17v5',
  wave:'M3 10v4M7 6v12M12 3v18M17 6v12M21 10v4',
  shield:'m12 2 8 3v6c0 5-4 8-8 11-4-3-8-6-8-11V5ZM8 12l3 3 5-6',
  github:'M8 21v-4c-5 1-5-3-7-3M16 21v-4c0-2-1-3-1-3 5 0 6-3 6-6 0-2-1-3-2-4 0-1 0-2-1-3-3 0-4 2-6 2S9 1 6 1C5 2 5 3 5 4 4 5 3 6 3 8c0 3 1 6 6 6 0 0-1 1-1 3',
  menu:'M4 6h16M4 12h16M4 18h16', 'arrow-up':'M12 19V5m-6 6 6-6 6 6',
  sun:'M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1 1M18 18l1 1M5 19l1-1M18 6l1-1M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  screen:'M3 3h18v14H3ZM8 21h8M12 17v4', bookmark:'M6 3h12v18l-6-4-6 4Z',
  refresh:'M20 7V2l-4 4M4 17v5l4-4M20 7a9 9 0 0 0-16 1M4 17a9 9 0 0 0 16-1',
  search:'M21 21l-6-6M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0',
  clock:'M12 7v5l3 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  check:'m5 12 4 4L19 6', sliders:'M4 7h16M4 17h16M8 4v6M16 14v6', close:'m6 6 12 12M6 18 18 6',
  play:'m9 5 11 7-11 7Z', file:'M6 2h8l5 5v15H5V2ZM14 2v6h5M8 13h8M8 17h6',
  mic:'M12 2a3 3 0 0 1 3 3v6a3 3 0 1 1-6 0V5a3 3 0 0 1 3-3ZM5 11a7 7 0 0 0 14 0M12 18v3M9 21h6',
  cpu:'M6 6h12v12H6ZM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4'
};
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  for (const [key, value] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':'1.5','stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'})) svg.setAttribute(key, value);
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', ICONS[name] || ICONS.file); svg.append(path); return svg;
}
document.querySelectorAll('[data-icon]').forEach(el => el.append(icon(el.dataset.icon)));
function node(tag, className, text) {
  const el = document.createElement(tag); if (className) el.className = className;
  if (text != null) el.textContent = String(text); return el;
}
function action(label, onClick, className = 'secondary', iconName) {
  const el = node('button', className); el.type = 'button';
  if (iconName) el.append(icon(iconName)); el.append(document.createTextNode(label));
  el.addEventListener('click', () => onClick(el)); return el;
}
function empty(target, title, description, iconName='layers', command) {
  const box=node('div','empty-state'), symbol=node('span','empty-symbol');symbol.append(icon(iconName));
  box.append(symbol,node('h3','',title),node('p','',description));
  if(command) box.append(action('Add some context ↗',()=>compose(command)));
  target.replaceChildren(box);
}
function errorIn(target, error, retry) {
  empty(target,'Couldn’t load this view',error.message || 'Check that Zeno is running, then try again.','refresh');
  if (retry) target.firstChild.append(action('Try again', retry));
}
async function api(path, body, timeout=30000, signal) {
  const controller = new AbortController();
  const relay = () => controller.abort();
  if(signal) {if(signal.aborted) controller.abort(); else signal.addEventListener('abort', relay, {once:true});}
  const timer = setTimeout(()=>controller.abort(), timeout);
  try {
    const options = {signal:controller.signal,cache:'no-store',headers:{'X-Zeno-Token':ZENO_TOKEN}};
    if(body !== undefined) {
      options.headers['Content-Type']='application/json';
      Object.assign(options,{method:'POST',body:JSON.stringify(body)});
    }
    const response = await fetch(path,options);
    const result = await response.json();
    if(!response.ok || result.error || (result.ok === false && !result.report)) throw new Error(result.error || result.message || result.detail || `Request failed (${response.status}). Try again.`);
    return result;
  } catch(error) {
    if(error.name==='AbortError') throw new Error('The request stopped responding. Check Zeno before trying again; an action may still be running.');
    if(error instanceof TypeError) throw new Error('Can’t reach Zeno. Start the local service, then try again.');
    throw error;
  } finally {clearTimeout(timer); if(signal) signal.removeEventListener('abort', relay);}
}
function setError(id, message='') {$(id).textContent=message;$(id).hidden=!message;}
let notifyTimer;
function notify(text) {clearTimeout(notifyTimer);$('notification').textContent=text;$('notification').hidden=false;notifyTimer=setTimeout(()=>$('notification').hidden=true,4500);}
async function busy(button, label, fn) {
  const saved=Array.from(button.childNodes);button.disabled=true;button.setAttribute('aria-busy','true');button.textContent=label;
  try{return await fn();} finally {button.replaceChildren(...saved);button.disabled=false;button.removeAttribute('aria-busy');}
}
const titles={models:'Models',system:'System',overlay:'Status overlay',studio:'Workspace',dock:'Zeno dock',home:'Home',approvals:'Approvals',memory:'Memory',modes:'Workspace',automation:'Automations',army:'Workflows',tools:'Tools',devices:'Devices',settings:'Settings',connections:'Connect',voice:'Voice studio',privacy:'Privacy & activity'};
let activeView='home', chatBusy=false, chatRequest=null, audio=null, memoryRequest=null;
const viewLoaders={models:loadRouting,system:loadSystemConsole,overlay:refreshOverlay,studio:loadStudio,approvals:loadApprovals,memory:loadMemory,modes:loadModes,automation:loadAutomation,army:loadArmy,tools:loadTools,devices:loadDevices,settings:()=>{loadModels();loadStartup();loadSystemConsole();},connections:()=>{loadServices(new URLSearchParams(location.hash.split('?')[1]||'').get('service'));},voice:loadVoice,privacy:loadPrivacy};
function closeMenu() {if ($('sidebar').open) $('sidebar').close();}
function openDrawer(id, focus) {
  const drawer=$(id);
  for(const open of document.querySelectorAll('dialog[open]'))if(open!==drawer)open.close();
  if(!drawer.open)drawer.showModal();
  if(focus)$(focus).focus();
}
function openTranscript(focus=false){openDrawer('transcript-panel',focus?'q':undefined);}
for(const dialog of document.querySelectorAll('dialog')){
  dialog.addEventListener('click',event=>{
    if(event.target!==dialog)return;
    const rect=dialog.getBoundingClientRect();
    if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)dialog.close();
  });
}
document.querySelectorAll('[data-close]').forEach(button=>button.addEventListener('click',()=>$(button.dataset.close).close()));
for(const [button,dialog] of [['menu-toggle','sidebar'],['right-toggle','context-rail']]){
  $(button).addEventListener('click',()=>{openDrawer(dialog);$(button).setAttribute('aria-expanded','true');});
  $(dialog).addEventListener('close',()=>$(button).setAttribute('aria-expanded','false'));
}
$('quick-open').addEventListener('click',()=>openDrawer('quick-panel'));
$('transcript-open').addEventListener('click',()=>openTranscript(true));
$('voice-line').addEventListener('click',()=>openTranscript());
$('sidebar').addEventListener('click',event=>{
  if(event.target.closest('.thread-link'))requestAnimationFrame(()=>openTranscript());
  else if(event.target.closest('a'))closeMenu();
});
function route() {
  const [view, params='']=location.hash.slice(1).split('?');activeView=view==='workflows'?'army':titles[view]?view:'home';
  document.body.dataset.view=activeView;
  document.querySelectorAll('.view').forEach(el=>el.hidden=el.id!=='view-'+activeView);
  document.querySelectorAll('[data-view]').forEach(el=>{if(el.dataset.view===activeView)el.setAttribute('aria-current','page');else el.removeAttribute('aria-current');});
  $('view-title').textContent=titles[activeView];document.title=`Zeno · ${titles[activeView]}`;closeMenu();
  if(activeView!=='home')for(const id of ['transcript-panel','quick-panel','context-rail'])if($(id).open)$(id).close();
  if(activeView!=='studio'){clearStudioPreview();stopGesture();}
  if(activeView==='memory') $('memory-query').value=new URLSearchParams(params).get('q')||'';
  if(activeView==='home'){
    openHomeConversation(params);
    loadReminders();
  }
  document.querySelectorAll('[data-os-view]').forEach(a=>{
    const views=(a.dataset.osView||'').split(',');
    const on=views.includes(activeView);
    a.classList.toggle('is-active',on);
    if(on)a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current');
  });
  if(viewLoaders[activeView]) viewLoaders[activeView]();
  const query=new URLSearchParams(params);
  if(activeView==='modes'&&query.get('tab')==='brain'){
    setBrainGraphView(query.get('graph')==='1',Number(query.get('note'))||null,false);
    setModesTab('brain');
  }
  if(activeView==='studio'&&query.get('tab')==='sequences')studioTab('sequences');
  if(activeView==='studio'&&query.get('tab')==='flowstate')studioTab('flowstate');
  if(activeView==='connections'&&query.has('service'))$('model-key-connections').open=false;
  if(activeView==='connections'&&query.has('keys')){
    const keys=$('model-key-connections');
    keys.open=true;
    keys.querySelector('summary').focus({preventScroll:true});
    requestAnimationFrame(()=>keys.scrollIntoView({block:'start'}));
  }
  if(activeView==='settings'&&query.has('model'))requestAnimationFrame(()=>$('model-heading').scrollIntoView({block:'center'}));
}
window.addEventListener('hashchange',()=>{route();$('main').focus({preventScroll:true});window.scrollTo(0,0);});
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();openPalette();}});
function compose(text) {
  if(activeView!=='home'){location.hash=threadHash(currentThread);route();}
  openTranscript(true);
  if(text!==undefined)$('q').value=text;
}
$('command-shortcut').addEventListener('click',()=>openPalette());
$('new-chat').addEventListener('click',async e=>{
  try {
    const {thread}=await busy(e.currentTarget,'Creating…',()=>api('/api/threads/new',{}));
    $('thread-query').value='';
    location.hash=threadHash(thread.id);route();loadThreads();
    openTranscript(true);
  } catch(error) {setError('thread-error',error.message);}
});
document.querySelectorAll('[data-compose]').forEach(el=>el.addEventListener('click',()=>compose(el.dataset.compose)));
document.querySelectorAll('[data-command]').forEach(el=>el.addEventListener('click',()=>{
  if(resumingThread||chatBusy||backendListening||readingFiles){notify('Wait for the current request.');return;}
  if(selectedFiles.length||$('q').value.trim()){notify('Finish or clear your current draft first.');return;}
  compose(el.dataset.command);$('command-form').requestSubmit();
}));
$('all-commands').addEventListener('click',()=>{location.hash='tools';});
function refreshClock(){
  const now=new Date();
  $('today').textContent=now.toLocaleDateString(undefined,{weekday:'long',month:'short',day:'numeric'});
  $('home-clock').textContent=now.toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'});
}
refreshClock();
setInterval(refreshClock,10000);
let turnLifecycle=[];
const cancelTurnButtons=document.querySelectorAll('[data-cancel-turn]');
let appConnected=false, pendingApprovals=0, serverWakeActive=false, backendListening=false, presenceStream={};
let welcomeMessage=null, welcomeRequest=0;
async function loadWelcome(){
  const request=++welcomeRequest;
  let message=null;
  try{message=(await api('/api/welcome')).welcome;}
  catch{}
  if(request!==welcomeRequest)return;
  welcomeMessage=message;
  refreshAppState();
}
function refreshAppState(){
  const state = !appConnected ? 'offline'
    : presenceStream.phase==='speaking' ? 'speaking'
    : chatBusy||['thinking','preparing'].includes(presenceStream.phase) ? 'thinking'
    : backendListening||presenceStream.awake||presenceStream.phase==='listening' ? 'listening' : 'online';
  document.body.dataset.state = state;
  $('stop-speaking').hidden = state !== 'speaking';
  const running=turnLifecycle.find(turn=>turn.thread===currentThread && turn.cancellable &&
    (!chatRequest || turn.request_id===chatRequest.id));
  cancelTurnButtons.forEach(button=>{
    button.hidden=!running;
    button.dataset.id=running?.id||'';
  });
  $('attention-link').hidden = state !== 'online' || !$('attention-link').textContent;
  const [label, detail] = {
    offline:['Local service unavailable','Start Zeno to reconnect.'],
    speaking:['Speaking', companionSettings.mic_enabled===false||backendListening||chatBusy?'':'Press Talk to interrupt.'],
    thinking:['Working','Processing your request.'],
    listening:['Listening','Go ahead.'],
    online:[welcomeMessage?.title||'Ready.',welcomeMessage?.detail||(companionSettings.mic_enabled===false
      ?'Mic off. Type a command or open Conversation.'
      :serverWakeActive?'Say “Hey Zeno” when ready.':'Ready when you are.')]
  }[state];
  if ($('presence-state').textContent!==label) $('presence-state').textContent=label;
  $('presence-detail').textContent=(state==='online'&&presenceStream.error)|| (presenceStream.speech_error&&state==='online'&&companionSettings.voice_replies?presenceStream.speech_error:detail);
  $('state-badge-text').textContent={offline:'OFFLINE',speaking:'SPEAKING',thinking:'WORKING',listening:'LISTENING',online:'LOCAL'}[state];
  $('presence-link').textContent=appConnected?'Connected locally':'Disconnected';
  $('wake-label').textContent=serverWakeActive?'Wake word on':'Wake word off';
  $('speak-now').disabled=resumingThread||backendListening||chatBusy||companionSettings.mic_enabled===false;
  $('speak-now').title=companionSettings.mic_enabled===false?'Turn the mic on below to talk':'Talk once without enabling the wake word';
  $('speak-now').setAttribute('aria-busy',String(backendListening));
  $('send').disabled=resumingThread||chatBusy||backendListening||readingFiles;
  $('attach-file').disabled=resumingThread||chatBusy||backendListening||readingFiles;
}
function setConnected(connected) {
  const restored=connected&&!appConnected;
  appConnected = connected; refreshAppState();
  if(restored)loadWelcome();
  $('sidebar-status').textContent=connected?'Connected locally':'Service unavailable';
  for(const id of ['local-dot','connection-dot'])$(id).className='status-dot '+(connected?'online':'offline');
  $('connection-status').textContent=connected?'Zeno is connected':'Connection interrupted';
  $('connection-description').textContent=connected?'The local service is reachable. Provider availability depends on your connections.':'Start the local service or check your connection. This page will try again.';
}
function updateInbox(count) {
  pendingApprovals = count; refreshAppState();
  $('approval-count').textContent=String(count);
  $('stage-count').textContent=count||'';
  $('menu-toggle').classList.toggle('has-pending',count>0);
  $('review-title').textContent=count?`${count} action${count===1?'':'s'} to review`:'You’re all caught up';
  $('review-description').textContent=count?'Take a look before Zeno carries them out.':'No actions are waiting for your approval.';
}
async function loadStatus() {
  try {
    const status=await api('/api/status');setConnected(true);
    $('facts-count').textContent=new Intl.NumberFormat().format(status.facts||0);
    $('knowledge-count').textContent=new Intl.NumberFormat().format(status.knowledge||0);
    const watchers=status.watchers||[];$('watcher-count').textContent=String(watchers.filter(w=>w.approved).length);
    updateInbox(status.pending_approvals||0);renderWatchers(watchers);renderGauges({memory:{used_pct:null}});loadRailServices();loadScreen();
  } catch(error) {setConnected(false);pendingApprovals=0;refreshAppState();for(const id of ['facts-count','knowledge-count','watcher-count','approval-count'])$(id).textContent='–';$('review-title').textContent='Inbox unavailable';$('review-description').textContent='Reconnect to check pending actions.';}
}
async function loadInsights() {
  try {
    const insights=await api('/api/system'), system=insights.system||{}, used=system.memory?.used_pct;
    renderGauges(system);
    $('memory-used').textContent=used!=null?`${used}%`:'Unavailable';
    $('disk-free').textContent=system.disk_free_gb!=null?`${system.disk_free_gb} GB`:'Unavailable';
    $('memory-bar').style.width=used!=null?`${Math.max(0,Math.min(100,used))}%`:'0%';
    if(used!=null)$('memory-meter').setAttribute('aria-valuenow',used);else $('memory-meter').removeAttribute('aria-valuenow');
    $('system-note').textContent=system.platform?`${system.platform} · Updated ${new Intl.DateTimeFormat(undefined,{hour:'numeric',minute:'2-digit'}).format(new Date())}`:'System details are unavailable.';
  } catch(error){$('system-note').textContent='System information is unavailable. Refresh the page to retry.';}
}
function when(timestamp) {if(!timestamp)return 'Not recorded';const date=new Date(Number(timestamp)*1000);return Number.isNaN(date.valueOf())?'Not recorded':new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}).format(date);}
function renderActivity(list, target, limit) {
  target.replaceChildren();
  if(!list.length){target.append(node('p','muted','No activity yet. Your recorded actions will appear here.'));return;}
  for(const entry of list.slice(0,limit)) {
    const row=node('div','activity-item'), body=node('div');row.append(node('span','activity-dot'));body.append(node('strong','',String(entry.action||'Action').replaceAll('_',' ')),node('p','',entry.detail||entry.actor||'Zeno'),node('time','',when(entry.created_at)));row.append(body);target.append(row);
  }
}
async function loadApprovals() {
  try {
    const {approvals=[]}=await api('/api/approvals');updateInbox(approvals.length);$('approvals').replaceChildren();
    if(!approvals.length){empty($('approvals'),'Nothing waiting on you','Important actions will appear here before Zeno carries them out.','check');return;}
    for(const item of approvals) {
      const row=node('article','item-row'),body=node('div','item-body'),actions=node('div','item-actions');
      body.append(node('h3','',String(item.kind).replaceAll('_',' ')),node('p','',item.detail),node('div','item-meta',`Request #${item.id} · ${when(item.created_at)}`));
      for(const approved of [false,true]) actions.append(action(approved?'Approve & execute':'Decline',async button=>{
        Array.from(actions.children).forEach(child=>child.disabled=true);
        try {
          await busy(button,approved?'Executing…':'Declining…',async()=>{
            const result=await api(approved?'/api/approve':'/api/deny',{id:item.id},120000);
            $('approval-result').hidden=false;$('approval-result').textContent=result.reply||'Decision recorded.';
          });await loadApprovals();loadStatus();
        }catch(error){$('approval-result').hidden=false;$('approval-result').textContent=error.message;}
        finally{Array.from(actions.children).forEach(child=>child.disabled=false);}
      },approved?'primary':'secondary'));
      row.append(body,actions);$('approvals').append(row);
    }
  }catch(error){errorIn($('approvals'),error,loadApprovals);}
}
$('refresh-approvals').addEventListener('click',e=>busy(e.currentTarget,'Refreshing…',loadApprovals));
function sourceNode(source) {
  const text=String(source||'Unspecified source');
  const chat=/^chat #(\d+)$/.exec(text);
  if(chat){
    const link=node('a','source-link',chat[1]==='0'?'Inbox':`Conversation #${chat[1]}`);
    link.href=threadHash(chat[1]);
    return link;
  }
  try {const url=new URL(text);if(['http:','https:'].includes(url.protocol)){const link=node('a','source-link',text);link.href=url.href;link.target='_blank';link.rel='noopener noreferrer';return link;}}catch(error){}
  return node('span','',text);
}
async function loadMemory() {
  if(memoryRequest)memoryRequest.abort();memoryRequest=new AbortController();const request=memoryRequest;
  const query=$('memory-query').value.trim(), search='?q='+encodeURIComponent(query);
  const results=$('memory-results'), conversations=$('memory-turns');
  $('memory-conversations').hidden=!query;
  conversations.replaceChildren();
  $('memory-turn-count').textContent='';
  const load = path => api(path+search,undefined,30000,request.signal);
  const turns = query ? load('/api/conversation').catch(error=>({error})) : null;
  try {
    const {facts=[]}=await load('/api/memory');
    if(request!==memoryRequest)return;
    results.replaceChildren();
    $('memory-count').textContent=`${facts.length} shown · ${query?'pinned matches first':'pinned first, then newest'}`;
    if(!facts.length)empty(results,query?'No matching facts':'A fresh page','Save something useful with “remember:”, or learn from a source.','bookmark','remember: ');
    for(const fact of facts) {const row=node('article','item-row'),body=node('div','item-body'),meta=node('div','item-meta');body.append(node('p','',fact.text));meta.append(sourceNode(fact.origin||fact.source),node('span','',when(fact.created_at)));if(fact.topic)meta.append(node('span','',fact.topic));body.append(meta);
      const editor=node('details','fact-editor');
      const field=node('textarea');field.value=fact.text;field.maxLength=2000;
      field.setAttribute('aria-label','Saved fact');
      const status=node('p','muted');status.setAttribute('role','status');
      const save=action('Save correction',()=>submit('edit'));
      const forget=action('Forget saved fact',()=>{
        if(window.confirm('Forget this saved fact? Conversation history is managed separately.'))submit('forget');
      });
      const controls=node('div','item-actions');controls.append(save,forget);
      editor.append(node('summary','','Manage fact'),field,controls,status);
      async function submit(kind){
        save.disabled=forget.disabled=true;
        try{
          await api('/api/memory/fact',{id:fact.id,action:kind,text:kind==='edit'?field.value:undefined});
          loadMemory();loadWelcome();
        }catch(error){status.textContent=error.message;}
        finally{save.disabled=forget.disabled=false;}
      }
      const pin=action(fact.pinned?'Unpin':'Pin',()=>submit(fact.pinned?'unpin':'pin'),'secondary','bookmark');
      pin.setAttribute('aria-pressed',String(!!fact.pinned));
      meta.append(pin);
      body.append(editor);
      row.append(body);results.append(row);
    }
  } catch(error){if(request===memoryRequest)errorIn(results,error,loadMemory);}
  if(!turns)return;
  const {turns: matches=[],error}=await turns;
  if(request!==memoryRequest)return;
  if(error){errorIn(conversations,error,loadMemory);return;}
  $('memory-turn-count').textContent=`${matches.length} shown · best matches first`;
  if(!matches.length){conversations.append(node('p','muted','No matching conversation.'));return;}
  for(const turn of matches) {
    const row=node('article','item-row'), body=node('div','item-body');
    const channel={voice:'Voice',terminal:'Terminal'}[turn.channel]||'Text';
    body.append(node('p','',turn.text),node('p','item-meta',`${channel} · ${when(turn.created_at)}`));
    row.append(body);conversations.append(row);
  }
}
$('memory-search').addEventListener('submit',e=>{e.preventDefault();const query=$('memory-query').value.trim(), hash='#memory'+(query?'?q='+encodeURIComponent(query):'');if(location.hash===hash)loadMemory();else location.hash=hash;});
function renderWatchers(watchers) {
  $('watchers').replaceChildren();
  if(!watchers.length){empty($('watchers'),'Nothing on watch yet','Add a YouTube or Instagram account. Zeno asks for your approval before watching.','flow','watch youtube ');return;}
  for(const watcher of watchers){const row=node('div','item-row'),body=node('div','item-body');body.append(node('h3','',watcher.platform),node('p','',watcher.target),node('div','item-meta',`${watcher.approved?'Approved':'Awaiting approval'} · Last run: ${watcher.last_run?when(watcher.last_run):'Not run yet'}`));row.append(body);$('watchers').append(row);}
}
async function loadAutomation() {
  loadStatus();
  loadSchedules();
}
async function loadStartup(){
  try{const state=await api('/api/autostart');$('autostart-switch').checked=!!state.registered;$('autostart-status').textContent=state.registered?`Enabled · Starts at your next login (${state.platform}).`:`Disabled · Start Zeno manually (${state.platform||'this machine'}).`;}
  catch(error){setError('autostart-error',error.message);}
}
async function loadSchedules() {
  const list=$('schedule-list');
  try {
    const {schedules}=await api('/api/schedules');
    const shortTime=new Intl.DateTimeFormat(undefined,{hour:'numeric',minute:'2-digit',timeZone:'UTC'});
    list.replaceChildren();
    for(const job of schedules){
      const row=node('article','item-row'), body=node('div','item-body');
      const [hour,minute]=(job.local_time||'').split(':').map(Number);
      const cadence=job.local_time ? `Daily at ${shortTime.format(Date.UTC(2026, 0, 1, hour, minute))} local time` :
        `Every ${new Intl.NumberFormat().format(job.every_seconds)} seconds`;
      body.append(node('h3','',job.name.replace(/^cmd:/,'')),
                  node('p','item-meta',`${cadence}${job.enabled?'':' · Disabled'}`));
      row.append(body);list.append(row);
    }
    if(!schedules.length)list.append(node('p','muted','No commands scheduled.'));
  } catch(error){errorIn(list,error,loadSchedules);}
}
$('autostart-switch').addEventListener('change',async e=>{const input=e.currentTarget,enabled=input.checked;input.disabled=true;setError('autostart-error');try{await api('/api/autostart/set',{enabled});notify(enabled?'Zeno will start at your next login.':'Startup disabled.');await loadStartup();}catch(error){await loadStartup();setError('autostart-error',error.message);}finally{input.disabled=false;}});
async function loadKeys() {
  // Keep in-progress key edits intact when navigating within the workspace.
  if($('keys').querySelector('form'))return;
  $('keys').replaceChildren(node('p','muted','Loading providers…'));
  try {
    const result=await api('/api/keys');$('keys').replaceChildren();
    const custom=result.custom||{};
    for(const [provider,masked] of Object.entries(result.status||{})) {
      if(provider==='meta')continue;
      const row=node('form','provider-row'),symbol=node('span','provider-symbol',(providerNames[provider]||provider).slice(0,1)),info=node('div'),wrap=node('div','provider-input-wrap'),controls=node('div','provider-input'),input=node('input'),label=node('label','',providerNames[provider]||provider),error=node('p','provider-error');
      let hasKey=!!masked&&!String(masked).includes('missing');input.type='password';input.id='key-'+provider;input.name=provider;input.autocomplete='off';input.spellcheck=false;input.placeholder=hasKey?'Replace saved key…':'Paste API key…';label.htmlFor=input.id;error.id=input.id+'-error';error.setAttribute('role','alert');input.setAttribute('aria-describedby',error.id);
      const statusText=provider==='custom'
        ? (hasKey||custom.base_url?`Saved · ${masked} · ${custom.base_url||'no base URL yet'}${custom.model?' · '+custom.model:''} · Not tested`:'No API key saved · add base URL, model and key below')
        : (hasKey?`Saved · ${masked} · Not tested`:'No API key saved');
      info.append(label,node('p','provider-status',statusText));
      const guide=providerGuides[provider];
      if(guide){
        info.append(node('p','provider-help',guide[1]));
        const link=node('a','text-link','Open provider console ↗');
        link.href=guide[0];link.target='_blank';link.rel='noopener noreferrer';
        info.append(link);
      }
      const save=node('button','secondary',provider==='custom'?'Save endpoint':'Save key');save.type='submit';controls.append(input,save);wrap.append(controls);
      let urlInput=null,modelInput=null;
      if(provider==='custom'){
        const extra=node('div','provider-input provider-extra');
        urlInput=node('input');urlInput.type='url';urlInput.id='custom-base-url';urlInput.name='custom_base_url';urlInput.autocomplete='off';urlInput.spellcheck=false;urlInput.placeholder='https://api.example.com/v1';urlInput.value=custom.base_url||'';urlInput.setAttribute('aria-label','Custom base URL');
        modelInput=node('input');modelInput.id='custom-model';modelInput.name='custom_model';modelInput.autocomplete='off';modelInput.spellcheck=false;modelInput.placeholder='Model name, e.g. gpt-4o-mini';modelInput.value=custom.model||'';modelInput.setAttribute('aria-label','Custom model name');
        extra.append(urlInput,modelInput);wrap.append(extra);
      }
      const test=action('Check this key',async button=>{
        error.textContent='';
        try {
          await busy(button,'Checking…',async()=>{
            const report=await api('/api/keys/test?scope=models&provider='+encodeURIComponent(provider),undefined,35000);
            error.textContent=report.report;
          });
        } catch(err){error.textContent=err.message;}
      },'secondary');
      const hint=node('p','provider-help','Save first, then check access. This check does not generate a model reply.');
      wrap.append(test,hint,error);row.append(symbol,info,wrap);
      row.addEventListener('submit',async e=>{e.preventDefault();error.textContent='';
        const body={provider,key:input.value.trim()};
        if(provider==='custom'){
          body.base_url=urlInput.value.trim();body.model=modelInput.value.trim();
          if(!body.base_url){error.textContent='Add the custom base URL first — e.g. https://api.example.com/v1';urlInput.focus();return;}
          if(!input.value.trim()&&!hasKey){error.textContent='Paste a key, then Save endpoint.';input.focus();return;}
        }else if(!input.value.trim()){error.textContent='Paste a key to save it.';input.focus();return;}
        input.readOnly=true;try{await busy(save,'Saving…',async()=>{const saved=await api('/api/keys',body);hasKey=true;if(provider==='custom'){hasKey=true;input.value='';info.querySelector(".provider-status").textContent=`Saved · ${saved.status?.custom||masked} · ${body.base_url}${body.model?' · '+body.model:''} · Not tested`;}else{input.value='';info.querySelector(".provider-status").textContent='Saved on this machine · Not tested';}});loadRouting();notify(provider==='custom'?'Custom endpoint saved. Use “Check this key” to verify access.':`${providerNames[provider]||provider} key saved.`);}catch(err){error.textContent=err.message;}finally{input.readOnly=false;}});
      $('keys').append(row);
    }
  }catch(error){errorIn($('keys'),error,loadKeys);}
}
$('test-keys').addEventListener('click',async e=>{const output=$('key-result');output.hidden=false;output.textContent='Testing configured keys. Providers may take a moment…';try{await busy(e.currentTarget,'Testing…',async()=>{const result=await api('/api/keys/test?scope=models',undefined,120000);output.textContent=result.report||'Checks completed.';});}catch(error){output.textContent=error.message;}});
$('model-key-connections').addEventListener('toggle',event=>{if(event.currentTarget.open)loadKeys();});
function voiceName(profile){return String(profile).replace(/^zeno_/, '').replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase());}
function loadVoicePreferences(data) {
  const input=$('kokoro-voice');
  input.replaceChildren(new Option('Use character voice',''));
  for(const voice of data.kokoro_voices||[])input.append(new Option(voice.label+' · '+voice.style,voice.id));
  input.value=data.kokoro_override||'';
  $('kokoro-speed').value=data.kokoro_speed||1.08;
  $('kokoro-speed-value').textContent=Number($('kokoro-speed').value).toFixed(2)+'×';
  $('private-voice').checked=Boolean(data.private_voice);
  const state=data.kokoro_ready?'Kokoro is ready.':'Kokoro needs its local runtime, model and voice files. An available fallback can still speak.';
  $('kokoro-readiness').textContent=state+(data.voice_is_local?' Speech synthesis is offline.':' Hindi text can use the online Hindi voice.');
}
async function previewVoice(button,body,errorId='voice-pref-error') {
  setError(errorId);
  if(audio){audio.pause();audio=null;}
  try{
    await busy(button,'Preparing…',async()=>{
      const result=await api('/api/voice/preview',body,35000);
      if(!result.wav_b64)throw new Error('No audio was returned.');
      audio=new Audio('data:audio/wav;base64,'+result.wav_b64);
      await audio.play();
      const label={hi:'Hindi',en:'English'}[body.language]||'Voice';
      $('voice-preview-status').textContent=label+' sample · '+result.engine;
      notify('Playing sample · '+result.engine);
    });
  }catch(error){setError(errorId,error.message);}
}
$('kokoro-speed').addEventListener('input',event=>{
  $('kokoro-speed-value').textContent=Number(event.target.value).toFixed(2)+'×';
});
$('voice-preferences').addEventListener('submit',async event=>{
  event.preventDefault();
  setError('voice-pref-error');
  const settings={voice:$('kokoro-voice').value,speed:Number($('kokoro-speed').value),private:$('private-voice').checked};
  try{
    await busy(event.submitter,'Saving…',()=>api('/api/voice/settings',settings));
    if(settings.private&&audio){audio.pause();audio=null;}
    await loadVoice();
    $('voice-preview-status').textContent='Saved. Play a sample to hear the new settings.';
  }catch(error){setError('voice-pref-error',error.message);}
});
for(const lang of ['en','hi'])$('voice-compare-'+lang).addEventListener('click',event=>previewVoice(event.currentTarget,{language:lang}));
function showCloudSpeech(data){
  const form=$('cloud-speech-form');
  form.elements.tts.value=data.tts;
  form.elements.stt.value=data.stt;
  const cooling=Object.entries(data.cooldown||{}).filter(([,seconds])=>seconds>0)
    .map(([key,seconds])=>key+' ('+seconds+' s)');
  $('cloud-speech-status').textContent='Keys available · '+(Object.keys(data.configured).filter(key=>data.configured[key]).join(', ')||'None')+
    (cooling.length?' · Using local speech while '+cooling.join(', ')+' is rate limited.':'');
}
$('cloud-speech-form').parentElement.addEventListener('toggle',async event=>{
  if(!event.currentTarget.open)return;
  try{showCloudSpeech(await api('/api/voice/cloud'));}
  catch(error){$('cloud-speech-status').textContent=error.message;}
});
$('cloud-speech-form').addEventListener('submit',async event=>{
  event.preventDefault();
  const form=event.currentTarget;
  try{
    const data=await busy(event.submitter,'Saving…',()=>api('/api/voice/cloud',Object.fromEntries(new FormData(form))));
    form.elements.key.value='';
    form.elements.voice_id.value='';
    showCloudSpeech(data);
  }catch(error){$('cloud-speech-status').textContent=error.message;}
});
async function loadVoice() {
  try {
    loadMicStatus(); loadAudioDevices(); loadCompanion();
    const data=await api('/api/voice',undefined,7000);$('selected-voice').textContent=data.details?.[data.current]?.label||voiceName(data.current||'No voice selected');$('voice-engines').textContent=data.engines||'No engines detected';$('voices').replaceChildren();
    loadVoicePreferences(data);
    for(const [index,profile] of (data.profiles||[]).entries()) {
      const selected=profile===data.current,row=node('article','item-row voice-row'+(selected?' selected':'')),body=node('div','item-body'),title=node('h3','',data.details?.[profile]?.label||voiceName(profile)),actions=node('div','item-actions');
      if(selected)title.append(node('span','selected-label','Selected'));
      body.append(title,node('p','',data.details?.[profile]?.description||'Voice profile'));
      actions.append(action('Preview',button=>previewVoice(button,{profile},'voice-error'),'secondary','play'));
      if(!selected)actions.append(action('Use voice',async button=>{setError('voice-error');try{await busy(button,'Selecting…',()=>api('/api/voice/set',{profile}));await loadVoice();notify('Voice selected: '+voiceName(profile));}catch(error){setError('voice-error',error.message);}}));
      row.append(node('span','voice-number',String(index+1).padStart(2,'0')),body,actions);$('voices').append(row);
    }
    if(!data.profiles?.length)empty($('voices'),'No voice profiles found','Run voice setup from the terminal to install a voice.','wave');
  }catch(error){errorIn($('voices'),error,loadVoice);}
}
async function loadAutonomy() {
  const wrap = $('autonomy-controls'); if (!wrap) return;
  try {
    const data = await api('/api/autonomy'), policy = data.autonomy || {};
    wrap.replaceChildren();
    for (const action of ['publish', 'send', 'build', 'deploy', 'trade']) {
      const label = node('label', 'autonomy-field', action[0].toUpperCase() + action.slice(1));
      const select = node('select');
      select.setAttribute('aria-label', action + ' autonomy');
      for (const mode of ['auto', 'approval']) {
        const option = node('option', '', mode === 'auto' ? 'Auto' : 'Approval');
        option.value = mode; select.append(option);
      }
      select.value = policy[action] || 'auto';
      select.addEventListener('change', async () => {
        setError('autonomy-error'); select.disabled = true;
        try {
          const saved = await api('/api/autonomy/set', {action, mode: select.value});
          notify(`${action[0].toUpperCase() + action.slice(1)} autonomy: ${saved.autonomy[action]}`);
        } catch (error) { setError('autonomy-error', error.message); loadAutonomy(); }
        finally { select.disabled = false; }
      });
      label.append(select); wrap.append(label);
    }
  } catch (error) { setError('autonomy-error', error.message); }
}
async function loadArmy() {
  try {
    const data = await api('/api/agents');
    const wrap = $('army-departments'); wrap.replaceChildren();
    for (const dept of data.departments || []) {
      const card = node('article', 'dept-card');
      const head = node('div', 'dept-head');
      head.append(node('span', 'dept-num', dept.number), node('h3', '', dept.name));
      card.append(head);
      if (dept.tagline) card.append(node('p', 'dept-tagline', dept.tagline));
      for (const agent of dept.agents || []) {
        const row = node('div', 'agent-row'), body = node('div', 'item-body');
        const title = node('h3', '');
        title.append(document.createTextNode(agent.name),
                     node('span', 'agent-status ' + agent.status,
                          agent.status === 'idle' ? 'Ready' : agent.status[0].toUpperCase() + agent.status.slice(1)));
        body.append(title, node('p', '', agent.mission),
                    node('div', 'item-meta', (agent.runs || agent.queued || agent.failed)
                      ? `${agent.runs} run(s) · ${agent.queued} queued · ${agent.failed} failed · last ${when(agent.last_run)}`
                      : 'No runs yet'));
        row.append(body, action('Assign', () => compose('objective ')));
        card.append(row);
      }
      wrap.append(card);
    }
    renderSidebarObjectives(data.recent_objectives || []);
    const recent = data.recent_objectives || [], box = $('army-objectives');
    box.replaceChildren();
    loadAutonomy();
    if (recent.length) {
      for (const o of recent) {
        const row = node('div', 'item-row'), body = node('div', 'item-body');
        const tasks = (o.tasks || []).filter(task => task.kind !== 'internal');
        const done = tasks.filter(t => t.status === 'done').length;
        body.append(node('h3', '', o.objective),
                    node('div', 'item-meta', `${outcomeLabel(o.status)} · ${tasks.length ? `${done}/${tasks.length} steps complete` : 'recorded'} · ${when(o.at)}`));
        if(o.status==='interrupted'){
          if(o.report)body.append(node('p','muted',o.report));
          body.append(action('Preview a new run',()=>compose('plan '+o.objective)));
        }
        if (tasks.length) {
          const trace = node('details', 'agent-trace');
          const summary = node('summary', '', `Execution trace (${done}/${tasks.length})`);
          trace.append(summary);
          for (const t of tasks) {
            const secs = (t.updated_at && t.created_at) ? Math.max(0, Math.round(t.updated_at - t.created_at)) : null;
            const line = node('div', 'trace-row');
            line.append(node('span', 'trace-status ' + t.status, outcomeLabel(t.status)),
                        node('span', 'trace-title', `${t.agent_id}: ${t.title}`),
                        node('span', 'trace-chip', secs != null ? secs + 's' : ''));
            if (t.output) line.append(node('p', 'trace-output', t.output));
            trace.append(line);
          }
          body.append(trace);
        }
        row.append(body); box.append(row);
      }
    } else empty(box, 'No workflow runs yet', 'Type objective <goal> to start a workflow.', 'flow');
    if ($('wf-stat-obj')) $('wf-stat-obj').textContent = String(recent.length);
  } catch (error) { errorIn($('army-departments'), error, loadArmy); }
}
$('refresh-army').addEventListener('click', e => busy(e.currentTarget, 'Refreshing…', () => Promise.all([loadArmy(), loadWorkflowsPage()])));
async function loadPrivacy() {
  loadCompanion();
  const results=await Promise.allSettled([api('/api/privacy'),api('/api/audit')]);
  if(results[0].status==='fulfilled') {
    const facts=results[0].value.facts||[];$('privacy').replaceChildren();
    if(!facts.length)empty($('privacy'),'Your memory is clear','Sources will appear here when Zeno saves facts.','shield');
    for(const item of facts) {
      const row=node('div','item-row'),body=node('div','item-body');body.append(sourceNode(item.source),node('p','',`${item.n} fact${item.n===1?'':'s'} · ${item.topic||'General context'}`));
      row.append(body,action('Delete source',async button=>{
        if(!confirm(`Permanently delete all saved facts from “${item.source}”? This cannot be undone.`))return;
        try{await busy(button,'Deleting…',async()=>{const result=await api('/api/privacy/purge',{source:item.source});$('privacy-result').textContent=`Deleted ${result.purged} saved facts.`;});loadPrivacy();loadStatus();}catch(error){$('privacy-result').textContent=error.message;}
      },'danger'));$('privacy').append(row);
    }
  }else errorIn($('privacy'),results[0].reason,loadPrivacy);
  if(results[1].status==='fulfilled'){renderActivity(results[1].value.audit||[],$('audit'),30);}else errorIn($('audit'),results[1].reason,loadPrivacy);
}
$('refresh-privacy').addEventListener('click',e=>busy(e.currentTarget,'Refreshing…',loadPrivacy));
$('clear-history').addEventListener('click',async e=>{
  if(!window.confirm('Delete your saved conversations from this device? Saved facts have their own controls below.'))return;
  try{
    const result=await busy(e.currentTarget,'Clearing…',()=>api('/api/conversation/clear',{}));
    $('clear-history-result').textContent=`Cleared ${result.deleted} saved exchanges.`;
    selectThread(0);clearDraft();drafts.clear();resetTranscript();
    await loadThreads();
  }catch(error){$('clear-history-result').textContent=error.message;}
});
function displayText(t){return String(t).replace(/\*\*/g,'').replace(/`/g,'').replace(/^#{1,6}\s+/gm,'').replace(/^(\s*)[-*•]\s+/gm,'$1• ');}
function setMessageBody(body,text){
  body.replaceChildren();
  if(String(text).startsWith('Objective:')){
    const lines=String(text).split('\n');
    body.append(node('p','',displayText(lines[0])));
    const steps=lines.filter(l=>/^[✓•✗]/.test(l));
    if(steps.length){
      const trace=node('details','agent-trace');
      trace.append(node('summary','','Execution trace'));
      for(const line of steps){
        const row=node('div','trace-row');
        row.append(node('span','trace-status '+(line[0]==='✓'?'done':line[0]==='✗'?'failed':'queued'),line[0]),
                   node('span','trace-title',line.slice(2)));
        trace.append(row);
      }
      body.append(trace);
    }
    const rest=lines.slice(1).filter(l=>!/^[✓•✗]/.test(l)).join('\n').trim();
    if(rest) body.append(node('pre','message-pre',displayText(rest)));
  } else {
    const prose=node('div');
    const parts=displayText(text).split('\n\nSecond Brain sources · ');
    for(const part of parts[0].split(/(https?:\/\/[^\s<>"']+)/g)){
      if(/^https?:\/\//i.test(part)){
        const href=part.replace(/[),.;!?]+$/,'');
        const link=node('a','source-link',href);
        link.href=href;link.target='_blank';link.rel='noopener noreferrer';
        prose.append(link,part.slice(href.length));
      }else prose.append(part);
    }
    body.append(prose);
    const cites=parts.slice(1).join('\n\nSecond Brain sources · ');
    if(cites){
      const row=node('p','item-meta','Second Brain sources ');
      for(const part of cites.split(/(Note #\d+)/g)){
        const note=part.match(/^Note #(\d+)$/);
        if(!note){row.append(part);continue;}
        const link=node('a','source-link',part);link.href='#modes?tab=brain&graph=1&note='+note[1];
        row.append(link);
      }
      body.append(row);
    }
  }
}
function showVoiceLine(turn){
  if(turn?.status)document.dispatchEvent(new CustomEvent('zeno-outcome',{detail:turn.status}));
  const line=$('voice-line');
  const text=displayText(turn?.reply||'').replace(/\s+/g,' ').trim();
  line.textContent=text.length>130?text.slice(0,127)+'…':text;
  line.hidden=!text;
}
function showExchange(turn){
  $('latest-exchange').hidden=!turn;
  $('latest-input').textContent=turn?.text||'';
  setMessageBody($('latest-reply'),turn?.reply||'');
  $('latest-approval').hidden=turn?.status!=='waiting_approval';
  $('latest-reply').scrollTop=0;
  syncHomeFeed(turn);
}
let homeCalOffset = 0;
function renderHomeCalendar(){
  const grid=$('home-calendar'),title=$('home-cal-title');
  if(!grid)return;
  const real=new Date();
  const view=new Date(real.getFullYear(),real.getMonth()+homeCalOffset,1);
  const year=view.getFullYear(),month=view.getMonth();
  const isCurrentMonth=year===real.getFullYear()&&month===real.getMonth();
  const today=real.getDate();
  if(title)title.textContent=view.toLocaleDateString(undefined,{month:'long',year:'numeric'});
  grid.replaceChildren();
  for(const d of ['S','M','T','W','T','F','S'])grid.append(node('span','home-cal-dow',d));
  const first=new Date(year,month,1).getDay();
  const days=new Date(year,month+1,0).getDate();
  for(let i=0;i<first;i++)grid.append(node('span','home-cal-day is-empty',''));
  for(let day=1;day<=days;day++){
    const isToday=isCurrentMonth&&day===today;
    const btn=document.createElement('button');
    btn.type='button';
    btn.className=isToday?'home-cal-day is-today':'home-cal-day';
    btn.textContent=String(day);
    if(isToday)btn.setAttribute('aria-current','date');
    btn.title=`Add reminder on ${view.toLocaleDateString(undefined,{month:'short'})} ${day}`;
    btn.addEventListener('click',openHomeReminderQuick);
    grid.append(btn);
  }
}
function openHomeReminderQuick(){
  const q=$('quick-open'),rf=$('reminder-form'),ro=$('reminder-open'),rt=$('reminder-text');
  if(q)q.click();
  if(rf&&rf.hidden&&ro)ro.click();
  if(rt)setTimeout(()=>rt.focus(),60);
}
if($('home-cal-prev'))$('home-cal-prev').addEventListener('click',()=>{homeCalOffset--;renderHomeCalendar();});
if($('home-cal-next'))$('home-cal-next').addEventListener('click',()=>{homeCalOffset++;renderHomeCalendar();});
if($('home-cal-today'))$('home-cal-today').addEventListener('click',()=>{homeCalOffset=0;renderHomeCalendar();});
if($('home-agenda-add'))$('home-agenda-add').addEventListener('click',openHomeReminderQuick);
function syncHomeAgenda(reminders){
  const list=$('home-agenda'),count=$('home-agenda-count');
  if(!list)return;
  const items=Array.isArray(reminders)?reminders:[];
  if(count)count.textContent=String(items.length);
  if(!items.length){
    list.replaceChildren(node('li','muted','No due reminders.'));
    return;
  }
  list.replaceChildren(...items.slice(0,4).map(r=>node('li','',r.text||'Reminder')));
}
function syncHomeFeed(turn){
  const badge=$('home-feed-badge'),inp=$('home-feed-input'),rep=$('home-feed-reply'),dot=$('home-feed-dot'),quick=$('home-feed-quick');
  if(!rep)return;
  if(!turn){
    if(badge){badge.textContent='IDLE';badge.dataset.status='';}
    if(dot)dot.classList.remove('is-live');
    if(inp)inp.hidden=true;
    if(quick)quick.hidden=false;
    rep.textContent='No recent output yet. Run a briefing or start talking.';
    rep.classList.add('muted');
    return;
  }
  const st=turn.status||'ready';
  if(badge){
    badge.textContent=st==='waiting_approval'?'APPROVAL':st==='failed'?'ERROR':st==='done'?'DONE':'LIVE';
    badge.dataset.status=st;
  }
  if(dot)dot.classList.toggle('is-live',st!=='failed'&&st!=='idle');
  if(quick)quick.hidden=true;
  if(inp){
    const q=(turn.text||'').trim();
    inp.hidden=!q;
    inp.textContent=q;
  }
  const clean=displayText(turn.reply||'').replace(/\s+/g,' ').trim();
  rep.textContent=clean||'Working…';
  rep.classList.remove('muted');
}
if($('home-feed-open'))$('home-feed-open').addEventListener('click',()=>{const t=$('transcript-open');if(t)t.click();});
let currentThread=0, threadInfo={id:0,title:'Inbox'}, threadListRequest=0, threadTimer, threadListVersion;
let conversationRequest=0, olderTurns=[], latestTurns=[], olderAvailable=false, transcriptVersion='';
let selectedFiles=[], readingFiles=false;
const drafts=new Map();
function threadHash(id){return `#home?thread=${id}`;}
let homeRequest=0, resumingThread=false, threadSelection=Promise.resolve();
async function openHomeConversation(params){
  const ticket=++homeRequest;
  const requested=new URLSearchParams(params).get('thread');
  resumingThread=true; refreshAppState();
  try{
    await threadSelection.catch(()=>{});
    if(ticket!==homeRequest||activeView!=='home')return;
    const id=Number(requested);
    if(requested!==null&&Number.isSafeInteger(id)&&id>=0){
      threadSelection=api('/api/threads/active',{id});
      await threadSelection;
      if(ticket===homeRequest&&activeView==='home')selectThread(id);
    }else{
      const saved=await api('/api/threads/active');
      if(ticket===homeRequest&&activeView==='home')selectThread(saved.id);
    }
  }catch(error){
    if(ticket===homeRequest&&activeView==='home')setError('command-error',error.message);
  }finally{
    if(ticket===homeRequest){
      resumingThread=false; refreshAppState();
      if(activeView==='home')loadConversation();
    }
  }
}
function resetTranscript(){
  ++conversationRequest;
  olderTurns=[];latestTurns=[];olderAvailable=false;transcriptVersion='';
  $('conversation').replaceChildren();$('older-turns').hidden=true;
  $('history-empty').hidden=false;$('history-empty').textContent='Loading messages…';
  showExchange(null);$('voice-line').hidden=true;
}
function selectThread(id){
  if(currentThread===id)return;
  if($('q').value||selectedFiles.length) drafts.set(currentThread,{text:$('q').value,files:selectedFiles});
  else drafts.delete(currentThread);
  currentThread=id;
  const draft=drafts.get(id);
  $('q').value=draft?.text||'';selectedFiles=draft?.files||[];renderAttachments();
  setError('command-error');
  threadInfo={id,title:id?'Loading…':'Inbox'};
  $('thread-rename').hidden=true;
  renderThreadHeading();resetTranscript();
  for(const link of $('thread-list').querySelectorAll('a')){
    if(link.getAttribute('href')===threadHash(id))link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
}
function renderThreadHeading(){
  $('thread-title').textContent=threadInfo.title||'New conversation';
  $('thread-actions').hidden=!currentThread||threadInfo.title==='Loading…';
  const pin=$('pin-thread'), label=threadInfo.pinned?'Unpin conversation':'Pin conversation';
  pin.setAttribute('aria-pressed',String(!!threadInfo.pinned));pin.setAttribute('aria-label',label);pin.title=label;
}
async function loadThreads(){
  const request=++threadListRequest, query=$('thread-query').value.trim();
  try {
    const {threads}=await api('/api/threads?q='+encodeURIComponent(query));
    if(request!==threadListRequest||query!==$('thread-query').value.trim())return;
    const version=JSON.stringify(threads.map(({id,title,pinned})=>[id,title,pinned]));
    if(version===threadListVersion)return;
    threadListVersion=version;
    const list=$('thread-list');
    const links=threads.map(thread=>{
      const link=node('a','thread-link');
      link.href=threadHash(thread.id);
      if(thread.id===currentThread&&activeView==='home')link.setAttribute('aria-current','page');
      link.append(icon(thread.pinned?'bookmark':thread.id?'chat':'inbox'),node('span','',thread.title||'New conversation'));
      link.title=thread.title||'New conversation';
      return link;
    });
    list.replaceChildren(...(links.length?links:[node('p','muted','No matching conversations.')]));
    setError('thread-error');
  } catch(error){if(request===threadListRequest)setError('thread-error',error.message);}
}
$('thread-query').addEventListener('input',()=>{clearTimeout(threadTimer);threadTimer=setTimeout(loadThreads,180);});
async function changeThread(path, data, button, label){
  const id=currentThread;
  try {
    const result=await busy(button,label,()=>api('/api/threads/'+path,{id,...data}));
    if(id===currentThread){
      if(result.deleted){clearDraft();drafts.delete(id);location.hash=threadHash(0);route();}
      else {threadInfo=result.thread;renderThreadHeading();$('thread-rename').hidden=true;}
    }
    await loadThreads();
  } catch(error){setError('command-error',error.message);}
}
$('pin-thread').addEventListener('click',e=>changeThread('update',{pinned:!threadInfo.pinned},e.currentTarget,'Saving…'));
$('rename-thread').addEventListener('click',()=>{
  $('thread-rename').hidden=false;$('thread-name').value=threadInfo.title;
  $('thread-name').select();$('thread-name').focus();
});
$('cancel-rename').addEventListener('click',()=>{$('thread-rename').hidden=true;$('rename-thread').focus();});
$('thread-rename').addEventListener('submit',e=>{
  e.preventDefault();const title=$('thread-name').value.trim();
  if(title)changeThread('update',{title},e.submitter||$('thread-rename').querySelector('[type=submit]'),'Saving…');
  else $('thread-name').focus();
});
$('delete-thread').addEventListener('click',e=>{
  if(chatBusy||backendListening){notify('Wait for the current request before deleting.');return;}
  if(confirm('Delete this conversation and its messages from this device?'))
    changeThread('delete',{},e.currentTarget,'Deleting…');
});
function renderTranscript(){
  const turns=[...olderTurns,...latestTurns];
  const version=JSON.stringify(turns.map(({id,status,action_output})=>[id,status,action_output]));
  if(version!==transcriptVersion){
    const list=$('conversation');
    const atEnd=list.scrollHeight-list.scrollTop-list.clientHeight<28;
    transcriptVersion=version;
    list.replaceChildren(...turns.map(turn=>{
      const pair=node('article','history-turn');
      const timestamp=node('time','',`${turn.channel==='voice'?'Voice':turn.channel==='terminal'?'Terminal':'Text'} · ${when(turn.created_at)}`);
      const input=node('p','history-input',turn.text), reply=node('div','history-reply');
      setMessageBody(reply,turn.reply);
      pair.append(timestamp,input);
      for(const name of turn.attachment_names||[])pair.append(node('span','history-attachment',name));
      pair.append(reply);
      if(turn.status){
        const receipt=node('div','turn-receipt');
        const tag=node('span','receipt-tag',outcomeLabel(turn.status));tag.dataset.outcome=turn.status;receipt.append(tag);
        if(turn.status==='waiting_approval'){
          const link=node('a','text-link',turn.approval_id?`Review #${turn.approval_id}`:'Review approval');
          link.href='#approvals';receipt.append(link);
        }
        if(turn.status==='failed'||turn.status==='clarify'){
          if(turn.status==='failed'){
            const setup=node('a','text-link','Check setup');
            const guide=Object.keys(SERVICE_LABELS).find(key=>[key,SERVICE_LABELS[key]].some(label=>turn.reply.toLowerCase().includes(label.toLowerCase())));
            const destination=guide?'#connections?service='+guide:/credentials|API key/i.test(turn.reply)?'#connections?keys=1':
              /AI connection|(?:AI|local) model|provider/i.test(turn.reply)?'#models':
              /microphone|recognizer/i.test(turn.reply)?'#voice':'';
            if(destination){setup.href=destination;receipt.append(setup);}
          }
          if(turn.text&&!turn.attachment_names?.length)receipt.append(action('Edit & retry',()=>{
            if($('q').value.trim()||selectedFiles.length){notify('Finish your current draft first.');return;}
            $('q').value=turn.text;
            $('q').focus();
          }));
        }
        if(turn.action_output){const result=node('div','receipt-output');setMessageBody(result,turn.action_output);receipt.append(result);}
        pair.append(receipt);
      }
      return pair;
    }));
    if(atEnd)list.scrollTop=list.scrollHeight;
  }
  $('older-turns').hidden=!olderAvailable;
  $('history-empty').hidden=!!turns.length;
  $('history-empty').textContent='Start with a thought, a question, or a task.';
  $('history-count').textContent=currentThread?`${turns.length} exchange${turns.length===1?'':'s'} shown`:
    'Background voice and terminal conversations';
}
async function loadConversation(){
  const request=++conversationRequest, id=currentThread;
  try{
    const {thread,turns,has_more}=await api('/api/conversation?thread='+id);
    if(request!==conversationRequest||id!==currentThread)return;
    if(!olderTurns.length)olderAvailable=has_more;
    const first=turns[0]?.id;
    if(olderTurns.length&&first) {
      const previous=new Map(olderTurns.concat(latestTurns.filter(turn=>turn.id<first)).map(turn=>[turn.id,turn]));
      olderTurns=[...previous.values()].sort((a,b)=>a.id-b.id);
    }
    if(transcriptVersion&&turns.at(-1)?.id!==latestTurns.at(-1)?.id&&turns.at(-1)?.channel==='voice')
      showVoiceLine(turns.at(-1));
    latestTurns=turns;threadInfo=thread;renderThreadHeading();renderTranscript();
    return turns;
  }catch(error){
    if(request!==conversationRequest)return;
    if(!latestTurns.length)$('history-empty').textContent=error.message;
    if(id&&error.message==='This conversation was deleted.'&&!chatBusy&&!backendListening){
      location.hash='#home';loadThreads();notify(error.message);
    }
  }
}
$('older-turns').addEventListener('click',async e=>{
  const id=currentThread, before=(olderTurns[0]||latestTurns[0])?.id;
  if(!before)return;
  try {
    const {turns,has_more}=await busy(e.currentTarget,'Loading…',()=>api(`/api/conversation?thread=${id}&before=${before}`));
    if(id!==currentThread)return;
    const list=$('conversation'), height=list.scrollHeight, position=list.scrollTop;
    olderTurns=turns.concat(olderTurns);olderAvailable=has_more;renderTranscript();
    list.scrollTop=position+list.scrollHeight-height;
  } catch(error){setError('command-error',error.message);}
});
function renderAttachments(){
  const list=$('attachment-list');
  list.replaceChildren(...selectedFiles.map((file,index)=>{
    const button=action(file.name+' ×',()=>{
      if(chatBusy||readingFiles)return;
      selectedFiles=selectedFiles.filter((_,i)=>i!==index);renderAttachments();
    },'attachment-chip','file');
    button.setAttribute('aria-label','Remove '+file.name);
    return button;
  }));
  list.hidden=$('attachment-note').hidden=!selectedFiles.length;
}
function clearDraft(){
  $('q').value='';selectedFiles=[];drafts.delete(currentThread);renderAttachments();
}
function finishCancelledChat(request){
  if(request!==chatRequest)return;
  chatRequest=null;chatBusy=false;
  if(currentThread===request.thread){
    showExchange({text:request.display,reply:'I stopped that request.',status:'cancelled'});
    if($('transcript-panel').open){
      if(request.draft&&!$('q').value.trim()&&!selectedFiles.length){
        $('q').value=request.draft.text;
        selectedFiles=request.draft.files;
        renderAttachments();
      }
      $('q').focus();
    }
  }
  refreshAppState();
}
$('attach-file').addEventListener('click',()=>$('file-input').click());
$('file-input').addEventListener('change',async e=>{
  const id=currentThread, input=e.currentTarget, files=Array.from(input.files), previous=selectedFiles;
  input.value='';
  if(!files.length)return;
  readingFiles=true;refreshAppState();setError('command-error');
  try {
    if(files.length+previous.length>3)throw new Error('Choose up to three text files.');
    if(files.some(file=>!/\.(txt|md|csv|log|json)$/i.test(file.name)||file.name.length>160))
      throw new Error('Choose TXT, MD, CSV, LOG, or JSON files with names up to 160 characters.');
    if(files.reduce((total,file)=>total+file.size,0)+previous.reduce((total,file)=>total+file.size,0)>48000)
      throw new Error('Attachments must total 48 KB or less.');
    const decoded=await Promise.all(files.map(async file=>{
      let text;
      try{text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());}
      catch(error){throw new Error(`${file.name} could not be read as UTF-8.`);}
      if(!text.trim()||text.includes('\0'))throw new Error(`${file.name} does not contain readable text.`);
      return {name:file.name,text,size:file.size};
    }));
    if(id===currentThread){selectedFiles=previous.concat(decoded);renderAttachments();}
  } catch(error){if(id===currentThread){setError('command-error',error.message);notify(error.message);}}
  finally{readingFiles=false;refreshAppState();}
});
async function runCommand(rawText,{useDraft=true}={}){
  const text=(rawText||'').trim();if(!text||chatBusy||backendListening||readingFiles)return false;
  const id=currentThread, files=useDraft?selectedFiles:[];
  const display=/\b(?:keys\s+set|vault\s+(?:set|unlock)|(?:set|save|add|change|enter)\s+(?:my\s+)?(?:[\w-]+\s+)?(?:api[ _-]*key|access[ _-]*token|password|pin))\b/i.test(text)?'Credential command':text;
  const request={id:crypto.getRandomValues(new Uint32Array(4)).join('-'),thread:id,display,
    draft:useDraft&&display===text?{text,files}:null};
  chatRequest=request;chatBusy=true;refreshAppState();setError('command-error');
  showExchange({text:display,reply:'One moment…'});if(useDraft)clearDraft();
  try{
    const result=await api('/api/chat',{text,thread_id:id,request_id:request.id,
      attachments:files.map(({name,text})=>({name,text}))},120000);
    if(chatRequest!==request)return false;
    if(result.status==='cancelled'){finishCancelledChat(request);return false;}
    if(id===currentThread){
      const saved=result.id&&activeView==='home' ? (await loadConversation())?.some(turn=>turn.id===result.id) : false;
      if(id===currentThread&&chatRequest===request){
        showExchange(saved?null:result);showVoiceLine(result);
        if(saved)$('conversation').scrollTop=$('conversation').scrollHeight;
      }
      if(result.history_warning)notify(result.history_warning);
    }
    if(chatRequest!==request)return false;
    loadThreads();loadStatus();loadReminders();loadWelcome();
    return !['failed','cancelled','partial','clarify'].includes(result.status);
  }catch(error){
    if(id===currentThread&&chatRequest===request){
      showExchange(null);setError('command-error',error.message);
      if(useDraft&&display===text&&!$('q').value&&!selectedFiles.length){$('q').value=text;selectedFiles=files;renderAttachments();}
    }
    return false;
  }
  finally{
    if(chatRequest===request){chatRequest=null;chatBusy=false;refreshAppState();}
  }
}
$('command-form').addEventListener('submit',e=>{e.preventDefault();runCommand($('q').value);});
$('q').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('command-form').requestSubmit();}});
$('reminder-open').addEventListener('click',()=>{
  const form=$('reminder-form');
  form.hidden=!form.hidden;
  $('reminder-open').setAttribute('aria-expanded',String(!form.hidden));
  if(!form.hidden)$('reminder-text').focus();
});
$('reminder-form').addEventListener('submit',async event=>{
  event.preventDefault();
  const text=$('reminder-text').value.trim();
  if(!text){$('reminder-text').focus();return;}
  if(resumingThread||chatBusy||backendListening||readingFiles){setError('quick-reminder-error','Wait for the current request.');return;}
  setError('quick-reminder-error');
  const button=event.submitter||$('reminder-form').querySelector('[type=submit]');
  const ok=await busy(button,'Setting…',()=>runCommand(`remind ${$('reminder-delay').value} | ${text}`,{useDraft:false}));
  if(ok){
    $('reminder-form').reset();$('reminder-form').hidden=true;
    $('reminder-open').setAttribute('aria-expanded','false');$('reminder-open').focus();
  }else setError('quick-reminder-error','The reminder could not be set. Check the conversation for details.');
});

async function backendListen(){
  if(chatBusy||backendListening)return;
  const id=currentThread;
  backendListening=true;setError('command-error');refreshAppState();
  showExchange(null);
  try{
    const result=await api('/api/listen',{timeout_s:10,execute:true,thread_id:id},80000);
    if(id===currentThread){
      const saved=result.id&&activeView==='home' ? (await loadConversation())?.some(turn=>turn.id===result.id) : false;
      if(id===currentThread){
        showExchange(saved?null:result);showVoiceLine(result);
        if(saved)$('conversation').scrollTop=$('conversation').scrollHeight;
      }
      if(result.history_warning)notify(result.history_warning);
    }
    loadThreads();loadStatus();loadReminders();loadWelcome();
  }catch(error){if(id===currentThread){setError('command-error',error.message);notify(error.message);}}
  finally{backendListening=false;refreshAppState();loadCompanion();}
}
$('speak-now').addEventListener('click',backendListen);
async function toggleMic(){
  setError('command-error');
  const next=!serverWakeActive;
  $('mic-button').disabled=true;
  try{
    const result=await api('/api/companion/set',{always_listening:next});
    await loadCompanion();
    if(next&&!serverWakeActive)throw new Error(result.detail||'Could not start the wake word listener. Open Voice Studio to check the microphone.');
    notify(serverWakeActive?'Wake word on. Say “Hey Zeno”.':'Wake word off.');
  }catch(error){setError('command-error',error.message);notify(error.message);}
  finally{$('mic-button').disabled=companionSettings.mic_enabled===false;}
}
$('mic-button').addEventListener('click',toggleMic);
$('mic-power').addEventListener('click',async e=>{
  const button=e.currentTarget, enabled=companionSettings.mic_enabled===false;
  button.disabled=true;
  try{await api('/api/mic/set',{enabled}); await loadCompanion(); loadMicStatus();}
  catch(error){await loadCompanion();notify(error.message);}
  finally{button.disabled=false;}
});
async function loadMicStatus(){
  try{
    const status=await api('/api/mic/status');
    const parts=[];
    parts.push(status.mic_enabled===false?'Microphone off':status.backend_listen?`${status.input_device} · ${status.engine}`:'No local speech recognizer available');
    parts.push(status.hotkey?.active?'Ctrl+Space hotkey active':status.hotkey?.available?'Ctrl+Space hotkey available':'Ctrl+Space hotkey needs pynput');
    if($('mic-panel-status'))$('mic-panel-status').textContent=parts.join(' · ');
    const hotkeyButton=$('hotkey-start');
    if(hotkeyButton){hotkeyButton.disabled=!status.hotkey?.available||!!status.hotkey?.active;hotkeyButton.textContent=status.hotkey?.active?'Ctrl+Space hotkey active':'Enable Ctrl+Space hotkey';}
  }catch(error){if($('mic-panel-status'))$('mic-panel-status').textContent='Microphone status unavailable. Check that Zeno is connected.';}
}
$('system-listen').addEventListener('click',async e=>{
  setError('mic-panel-error');
  try{
    const result=await busy(e.currentTarget,'Listening…',()=>api('/api/listen',{timeout_s:10,execute:false},25000));
    $('mic-panel-status').textContent=`Heard “${result.text}”.`;
  }catch(error){setError('mic-panel-error',error.message);}
});
$('hotkey-start').addEventListener('click',async e=>{setError('mic-panel-error');try{await busy(e.currentTarget,'Enabling…',()=>api('/api/hotkey/start',{combo:'ctrl+space'}));notify('Ctrl+Space voice hotkey active.');loadMicStatus();}catch(error){setError('mic-panel-error',error.message);}});
let companionSettings={mic_enabled:true,always_listening:false,voice_replies:true,followup_seconds:12};
function syncCompanionButtons(){
  const off=companionSettings.mic_enabled===false;
  $('mic-power-label').textContent=off?'Mic off':'Mic on';
  $('mic-power').setAttribute('aria-pressed',String(off));
  for(const id of ['system-listen','mic-button','wake-service-toggle','companion-listen'])$(id).disabled=off;
  const listen=$('companion-listen'), voice=$('companion-voice'), follow=$('companion-followup');
  if(listen){listen.textContent='Always listening: '+(companionSettings.always_listening?'ON':'OFF');listen.setAttribute('aria-pressed',String(!!companionSettings.always_listening));}
  if(voice){voice.textContent='Spoken replies: '+(companionSettings.voice_replies?'ON':'OFF');voice.setAttribute('aria-pressed',String(!!companionSettings.voice_replies));}
  if(follow){follow.textContent='Follow-up window: '+(companionSettings.followup_seconds||12)+'s';}
  $('speech-label').textContent=companionSettings.voice_replies?'Voice on':'Voice muted';
  $('speech-toggle').setAttribute('aria-pressed',String(companionSettings.voice_replies));
  $('cloud-vision').checked=companionSettings.cloud_vision===true;
}
async function loadCompanion(){
  try{
    const status=await api('/api/companion');
    companionSettings={...companionSettings,...(status.settings||{})};
    serverWakeActive=!!status.active;
    syncCompanionButtons();
    const stream=status.streaming||{};
    if(activeView!=='home')presenceStream=stream;
    if($('companion-status'))$('companion-status').textContent=companionSettings.mic_enabled===false?'Microphone off.':status.active
      ? (stream.awake?'Listening now — awake and waiting for your directive.':'Listening in the background for “Hey Zeno”.')
      : (companionSettings.always_listening?'Companion is starting or paused. Choose Enable wake word.':'Enable the wake word to listen in the background.');
    if($('companion-engine'))$('companion-engine').textContent='Ears: '+(stream.engine&&stream.engine!=='none'?stream.engine:'no speech engine')+(status.mode&&status.mode!=='off'?` · ${status.mode}`:'');
    $('companion-heard').textContent=stream.error||stream.speech_error||
      (status.active&&stream.last_wake_check)||'Say “Hey Zeno” followed by a message.';
    $('mic-button').setAttribute('aria-pressed',String(serverWakeActive));
      refreshAppState();
  }catch(error){if($('companion-status'))$('companion-status').textContent='Companion status unavailable. Check that Zeno is connected.';}
}
let screenWatching=false;
async function loadScreen(){
  try{
    const st=await api('/api/screen/status');
    screenWatching=!!st.watching;
    const btn=$('screen-watch-toggle');
    if(btn){btn.textContent=st.watching?'Screen watch: ON':'Screen watch: OFF';btn.setAttribute('aria-pressed',String(st.watching));}
    const el=$('screen-now');
    if(el){
      if(st.watching&&st.last_text)el.textContent=`${st.last_title?st.last_title+' · ':''}${st.last_text}`;
      else if(st.watching)el.textContent=st.ocr_available?'Screen watch is on. Local OCR is ready.':'Screen watch is on. Check Privacy for the available analysis settings.';
      else el.textContent='Screen watch is off. Look now reads the screen once.';
    }
  }catch(error){const el=$('screen-now');if(el)el.textContent='Screen awareness unavailable.';}
}
$('screen-look').addEventListener('click',()=>{location.hash=threadHash(currentThread);route();openTranscript();runCommand('what do you see?',{useDraft:false});});
$('screen-watch-toggle').addEventListener('click',async e=>{setError('screen-error');try{await busy(e.currentTarget,'Working…',()=>api('/api/screen/watch',{enabled:!screenWatching}));notify(screenWatching?'Screen watch off.':'Screen watch on.');loadScreen();}catch(error){setError('screen-error',error.message);}});
let presencePolling=false, lastPresencePoll=0;
async function pollMicLive(){
  if(document.hidden||activeView!=='home'||presencePolling)return;
  const now=performance.now();
  if(document.body.dataset.state==='online'&&now-lastPresencePoll<280)return;
  lastPresencePoll=now;
  presencePolling=true;
  try{
    presenceStream=await api('/api/mic/level',undefined,1800);
    refreshAppState();
  }catch(error){
    presenceStream={};refreshAppState();
  }
  finally{presencePolling=false;}
}
async function setCompanionPatch(patch,message){
  setError('companion-error');
  try{
    const result=await api('/api/companion/set',patch);
    companionSettings={...companionSettings,...(result.settings||{})};
    serverWakeActive=!!result.active;
    syncCompanionButtons();notify(message);await loadCompanion();
  }catch(error){setError('companion-error',error.message);if(activeView==='home')notify(error.message);}
}
$('speech-toggle').addEventListener('click',async e=>{
  const button=e.currentTarget, enabled=!companionSettings.voice_replies;
  button.disabled=true;
  try{await setCompanionPatch({voice_replies:enabled},enabled?'Spoken replies on.':'Spoken replies muted.');}
  finally{button.disabled=false;}
});
async function loadWakeService(){
  const button = $('wake-service-toggle');
  await loadCompanion();
  if (button) button.textContent = serverWakeActive ? 'Disable wake word' : 'Enable wake word';
}
async function loadModels(){
  try{
    const data=await api('/api/models');
    const select=$('model-select');if(!select)return;
    select.replaceChildren();
    const models=data.models||[];
    if(!models.length){
      const opt=node('option','','No desktop models found — start OpenCode desktop');opt.value='';select.append(opt);
    }else{
      const groups={};
      for(const id of models){const provider=id.includes('/')?id.split('/')[0]:'opencode';(groups[provider]=groups[provider]||[]).push(id);}
      for(const provider of Object.keys(groups).sort()){
        const group=document.createElement('optgroup');group.label=provider;
        for(const id of groups[provider]){
          const opt=document.createElement('option');opt.value=id;opt.textContent=id.includes('/')?id.slice(id.indexOf('/')+1):id;
          if(id===data.current)opt.selected=true;
          group.append(opt);
        }
        select.append(group);
      }
    }
    $('model-source').textContent=data.source==='opencode-desktop'?'Live from OpenCode desktop':'Desktop service not reachable';
    $('model-current').textContent=data.current||'Not set';
    if(data.source==='opencode-desktop'&&!data.current){
      select.selectedIndex=0;
      $('model-result').textContent='Choose a model and press “Use model”.';
    }
  }catch(error){setError('model-error',error.message);}
}
$('model-save').addEventListener('click',async()=>{
  setError('model-error');const select=$('model-select');
  if(!select||!select.value){setError('model-error','Start OpenCode desktop so Zeno can list models.');return;}
  try{
    await busy($('model-save'),'Saving…',()=>api('/api/models/set',{model:select.value}));
    loadRouting();$('model-current').textContent=select.value;$('model-result').textContent='Saved. New conversations use '+select.value+'.';
    notify('Brain model set to '+select.value);loadModels();
  }catch(error){setError('model-error',error.message);}
});
$('model-test').addEventListener('click',async()=>{
  setError('model-error');$('model-result').textContent='';const select=$('model-select');
  try{
    const result=await busy($('model-test'),'Testing…',()=>api('/api/models/test',{model:select?select.value:''},120000));
    $('model-result').textContent='Model replied: '+(result.reply||'(empty reply)');
  }catch(error){setError('model-error',error.message);}
});
$('companion-listen').addEventListener('click',()=>setCompanionPatch({always_listening:!companionSettings.always_listening},companionSettings.always_listening?'Companion listening paused.':'Companion listening enabled.'));
$('companion-voice').addEventListener('click',()=>setCompanionPatch({voice_replies:!companionSettings.voice_replies},companionSettings.voice_replies?'Spoken replies off.':'Spoken replies on.'));
$('companion-followup').addEventListener('click',()=>{
  const options=[8,12,20,30];const next=options[(options.indexOf(Number(companionSettings.followup_seconds)) + 1) % options.length] || 12;
  setCompanionPatch({followup_seconds:next},'Follow-up window: '+next+'s.');
});
async function loadMicLevel(){
  const bar = $('mic-level-bar'), text = $('mic-level-text');
  if (!bar || !text || activeView !== 'voice') return;
  try {
    const status = await api('/api/mic/level');
    const pct = Math.min(100, Math.round((status.level || 0) * 300));
    bar.style.width = pct + '%';
    text.textContent = companionSettings.mic_enabled===false?'Microphone off.':status.active
      ? `Microphone level: ${pct}% · ${status.awake ? 'awake — listening for your directive' : pct > 5 ? 'hearing you' : 'streaming, waiting for speech'} · ${status.engine || 'asr'}`
      : (status.available ? 'Microphone level: companion is paused — turn Always listening on' : 'Microphone level: streaming unavailable (install sounddevice)');
    if (status.mic_enabled===false) text.textContent='Microphone off.';
    else if (status.error) text.textContent = 'Microphone stream error: ' + status.error;
  } catch (error) { text.textContent = 'Microphone level unavailable — check the local service.'; }
}

$('wake-service-toggle').addEventListener('click', async e => {
  setError('mic-panel-error');
  try {
    await busy(e.currentTarget, 'Working…', () => api(serverWakeActive ? '/api/wake/stop' : '/api/wake/start', {}));
    serverWakeActive=!serverWakeActive;
    notify(serverWakeActive ? 'Background companion ears started.' : 'Background companion ears stopped.');
    await loadCompanion();
  } catch (error) { setError('mic-panel-error', error.message); }
});
window.addEventListener('beforeunload',e=>{if($('q').value.trim()||Array.from(document.querySelectorAll('#keys input')).some(el=>el.value.trim())){e.preventDefault();e.returnValue='';}});
document.querySelectorAll('[data-goto]').forEach(btn => btn.addEventListener('click', () => { location.hash = '#' + btn.dataset.goto; }));
const PALETTE_ITEMS = [
  {label:'Models · live activity',hint:'Routing',run:()=>{location.hash='models';}},
  ...['home:Companion', 'approvals:Approvals', 'memory:Memory', 'automation:Automations', 'workflows:Workflows', 'tools:Tools', 'devices:Devices', 'settings:Settings Hub', 'connections:Connections', 'voice:Voice Studio', 'privacy:Privacy & Activity'].map(s => {
    const [hash, label] = s.split(':');
    return {label: 'Go to ' + label, hint: 'Page', run: () => { location.hash = '#' + hash; }};
  }),
  {label: 'Morning briefing', hint: 'Command', run: () => { location.hash = 'home'; runCommand('briefing'); }},
  {label: 'System status', hint: 'Command', run: () => { location.hash = 'home'; runCommand('system status'); }},
  {label: 'Proactive check', hint: 'Command', run: () => { location.hash = 'home'; runCommand('proactive'); }},
  {label: 'What do you see?', hint: 'Command', run: () => { location.hash = 'home'; runCommand('what do you see?'); }},
  {label: 'Run a workflow', hint: 'Objective', run: () => compose('objective ')},
  {label: 'Draft a website from video notes', hint: 'Tools', run: () => compose('watch and build ')},
  {label: 'Import video notes', hint: 'Tools', run: () => compose('watch and learn ')},
  {label: 'Build a website for…', hint: 'Build', run: () => compose('build a website for ')},
  {label: 'Research a topic and save sources', hint: 'Research', run: () => compose('research ')},
  {label: 'Plan an objective (dry run)', hint: 'Objective', run: () => compose('plan ')},
  {label: 'Circuit advisor', hint: 'Devices', run: () => { location.hash = 'devices'; setTimeout(() => $('circuit-q').focus(), 60); }},
  {label: 'Brain model — choose OpenCode desktop model', hint: 'Settings', run: () => { location.hash = 'settings'; setTimeout(() => { loadModels(); $('model-select').focus(); }, 80); }},
  {label: 'Companion mode — always listening', hint: 'Voice', run: () => { location.hash = 'voice'; }},
  {label: 'Workflow roles and status', hint: 'Command', run: () => { location.hash = 'home'; runCommand('agents'); }},
  {label: 'Approval policy', hint: 'Workflows', run: () => { location.hash = 'workflows'; }},
  {label: 'Commands help', hint: 'Command', run: () => { location.hash = 'home'; runCommand('help'); }},
];
let paletteFiltered = PALETTE_ITEMS, paletteIndex = 0;
function renderPalette(query) {
  const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
  paletteFiltered = PALETTE_ITEMS.filter(item => tokens.every(t => item.label.toLowerCase().includes(t)));
  paletteIndex = Math.min(paletteIndex, Math.max(0, paletteFiltered.length - 1));
  const list = $('palette-list'); list.replaceChildren();
  if (!paletteFiltered.length) { list.append(node('p', 'muted palette-empty', 'No matches — try “objective”, “circuit” or a page name.')); return; }
  paletteFiltered.forEach((item, i) => {
    const btn = node('button', 'palette-item' + (i === paletteIndex ? ' active' : ''));
    btn.type = 'button'; btn.setAttribute('role', 'option');
    btn.append(document.createTextNode(item.label), node('span', 'palette-hint', item.hint));
    btn.addEventListener('click', () => { closePalette(); item.run(); });
    btn.addEventListener('mouseenter', () => { paletteIndex = i; renderPalette($('palette-input').value); });
    list.append(btn);
  });
}
function openPalette() {
  openDrawer('palette-scrim'); paletteIndex = 0;
  $('palette-input').value = ''; renderPalette('');
  requestAnimationFrame(() => $('palette-input').focus());
}
function closePalette() { if($('palette-scrim').open)$('palette-scrim').close(); }
$('palette-input').addEventListener('input', e => { paletteIndex = 0; renderPalette(e.target.value); });
$('palette-input').addEventListener('keydown', e => {
  if (e.key === 'ArrowDown') { e.preventDefault(); paletteIndex = Math.min(paletteFiltered.length - 1, paletteIndex + 1); renderPalette(e.target.value); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); paletteIndex = Math.max(0, paletteIndex - 1); renderPalette(e.target.value); }
  else if (e.key === 'Enter') { e.preventDefault(); const item = paletteFiltered[paletteIndex]; if (item) { closePalette(); item.run(); } }
  else if (e.key === 'Escape') { closePalette(); }
});
$('palette-scrim').addEventListener('click', e => { if (e.target === $('palette-scrim')) closePalette(); });
function renderGauges(sys) {
  if (!sys) return;
  const mem = sys.memory?.used_pct;
  if (mem != null) {
    $('gauge-mem-val').textContent = mem + '%';
    $('gauge-mem-bar').style.width = Math.min(100, mem) + '%';
  }
  if (sys.disk_free_gb != null) {
    $('gauge-disk-val').textContent = sys.disk_free_gb + ' GB';
    if (sys.disk_total_gb) $('gauge-disk-bar').style.width = Math.round(sys.disk_free_gb / sys.disk_total_gb * 100) + '%';
  }
  $('gauge-appr-val').textContent = String(pendingApprovals);
  $('gauge-appr-bar').style.width = Math.min(100, pendingApprovals * 25) + '%';
}
async function loadRailServices() {
  const wrap = $('rail-services'); if (!wrap) return;
  try {
    const data = await api('/api/services/status');
    wrap.replaceChildren();
    for (const [key, label] of Object.entries(SERVICE_LABELS)) {
      const st = data[key] || {};
      const row = node('div', 'metric-row');
      row.append(node('span', '', label), serviceLink(key,st,st.state||'Unverified'));
      wrap.append(row);
    }
  } catch (error) { wrap.replaceChildren(node('p', 'muted', 'Services unavailable')); }
}
function renderSidebarObjectives(recent) {
  const box = $('sidebar-objectives'); if (!box) return;
  box.replaceChildren();
  if (!recent?.length) { box.append(node('p', 'muted', 'No objectives yet')); return; }
  for (const o of recent.slice(0, 3)) {
    const item = node('a', 'sidebar-objective');
    item.href = '#army';
    item.append(node('span', 'sidebar-objective-text', o.objective || ''), node('span', 'sidebar-objective-status', o.status || 'done'));
    box.append(item);
  }
}
async function loadSidebarObjectives() {
  try { const d = await api('/api/agents'); renderSidebarObjectives(d.recent_objectives || []); } catch (e) { /* sidebar is decorative */ }
}
function deviceCard(title, lines) {
  const card = node('article', 'device-card');
  card.append(node('h3', '', title));
  for (const line of lines) card.append(node('p', '', line));
  return card;
}
const phoneDialog=$('phone-dialog');
let phonePoll=0;
async function refreshPhoneCompanion(){
  const state=await api('/api/phone-companion');
  const address=$('phone-address'), chosen=address.value;
  if(address.dataset.choices!==(state.addresses||[]).join(',')){
    address.dataset.choices=(state.addresses||[]).join(',');
    address.replaceChildren(...(state.addresses||[]).map(ip=>{
      const option=node('option','',ip);option.value=ip;return option;
    }));
    if((state.addresses||[]).includes(chosen))address.value=chosen;
  }
  $('phone-qr-create').disabled=!address.options.length;
  $('phone-stop').hidden=!state.active;
  $('phone-resume').hidden=state.active||!state.devices?.length;
  $('phone-resume').disabled=!address.options.length;
  const devices=$('phone-devices');devices.replaceChildren();
  if(!$('phone-code').hidden&&state.pairing!=='waiting'){
    $('phone-code').hidden=true;
    $('phone-feedback').textContent=state.pairing==='expired'?'Code expired. Generate a new code.':'Phone paired.';
  }
  for(const dev of state.devices||[]){
    const row=node('div','item-row');
    row.append(node('strong','',dev.name),action('Forget device',async()=>{
      try{await api('/api/phone-companion/forget',{id:dev.id});await refreshPhoneCompanion();}
      catch(error){$('phone-feedback').textContent=error.message;}
    }));
    devices.append(row);
  }
}
$('phone-add').addEventListener('click',async()=>{
  phoneDialog.showModal();
  try{await refreshPhoneCompanion();}catch(error){$('phone-feedback').textContent=error.message;}
  phonePoll=setInterval(()=>refreshPhoneCompanion().catch(()=>{}),2500);
});
phoneDialog.addEventListener('close',()=>{clearInterval(phonePoll);loadDevices();});
$('phone-qr-create').addEventListener('click',async e=>{
  try{
    const result=await busy(e.currentTarget,'Generating…',()=>api('/api/phone-companion/start',{address:$('phone-address').value}));
    $('phone-qr').src='data:image/png;base64,'+result.qr;
    $('phone-link').href=result.url;$('phone-code').hidden=false;
    $('phone-feedback').textContent='Waiting for phone confirmation…';
    await refreshPhoneCompanion();
  }catch(error){$('phone-feedback').textContent=error.message;}
});
$('phone-resume').addEventListener('click',async e=>{
  try{
    await busy(e.currentTarget,'Resuming…',()=>api('/api/phone-companion/start',{address:$('phone-address').value,reconnect:true}));
    $('phone-feedback').textContent='Phone access is open. Reopen the saved link on your phone.';
    await refreshPhoneCompanion();
  }catch(error){$('phone-feedback').textContent=error.message;}
});
$('phone-stop').addEventListener('click',async e=>{
  try{
    await busy(e.currentTarget,'Stopping…',()=>api('/api/phone-companion/stop',{}));
    $('phone-code').hidden=true;$('phone-feedback').textContent='Phone access stopped. Pairings are still saved.';
    await refreshPhoneCompanion();
  }catch(error){$('phone-feedback').textContent=error.message;}
});
async function refreshGroups(){
  const wrap=$('groups-list');
  if(!wrap)return;
  const data=await api('/api/groups?history=1');
  wrap.replaceChildren();
  for(const group of data.groups||[]){
    const row=node('div','item-row');
    const head=node('div');
    head.append(node('strong','',group.name),
      node('span','muted',' · '+(group.members||[]).length+' members · '+(group.message_count||0)+' messages'));
    row.append(head);
    row.append(node('p','muted',(group.members||[]).map(m=>m.kind+':'+m.ref_id).join(', ')||'No members yet — add an agent below.'));
    for(const m of (group.messages||[]).slice(-10))
      row.append(node('p','',(m.sender_id||m.sender_kind)+': '+m.text));
    const form=node('form','inline-form');
    const input=node('input');
    input.placeholder='Message the group…';input.maxLength=4000;
    input.setAttribute('aria-label','Message '+group.name);
    const send=node('button','secondary','Send');send.type='submit';
    form.append(input,send);
    form.addEventListener('submit',async e=>{
      e.preventDefault();
      const text=input.value.trim();
      if(!text)return;
      try{await api('/api/groups/chat',{group_id:group.id,text,sender_kind:'human',sender_id:'pc'});input.value='';await refreshGroups();}
      catch(error){$('groups-status').textContent=error.message;}
    });
    row.append(form);
    const agentRow=node('div','inline-actions');
    for(const agentId of ['critic','marketer']){
      agentRow.append(action('+ '+agentId,async()=>{
        try{await api('/api/groups/members/add',{group_id:group.id,kind:'agent',ref_id:agentId});await refreshGroups();}
        catch(error){$('groups-status').textContent=error.message;}
      }));
    }
    row.append(agentRow);
    wrap.append(row);
  }
  if(!wrap.children.length)wrap.append(node('p','muted','No groups yet. Create one above.'));
}
$('group-create-form')?.addEventListener('submit',async e=>{
  e.preventDefault();
  try{
    await api('/api/groups/create',{name:new FormData(e.currentTarget).get('name')});
    e.currentTarget.reset();
    await refreshGroups();
    $('groups-status').textContent='Group created.';
  }catch(error){$('groups-status').textContent=error.message;}
});
refreshGroups().catch(()=>{});
async function loadDevices() {
  const wrap = $('devices-grid');
  try {
    const d = await api('/api/devices');
    wrap.replaceChildren();
    const entities = d.entities || [];
    const home = deviceServiceCard('smart_home',d.services?.smart_home);
    for(const entity of entities){
      const row=node('div','device-entity');
      const detail=node('div');
      detail.append(node('strong','',entity.name||entity.entity_id),node('p','',entity.state||'State unavailable'));
      row.append(detail);
      if(/^(light|switch|input_boolean)\.[a-z0-9_]+$/.test(entity.entity_id)&&['on','off'].includes(entity.state)){
        const target=entity.state==='on'?'off':'on';
        row.append(action(`Prepare ${target}`,()=>compose(`home ${target} ${entity.entity_id}`)));
      }
      home.append(row);
    }
    wrap.append(home);
    const tuya=deviceServiceCard('tuya',d.services?.tuya);
    for(const id of d.tuya_ids||[])tuya.append(node('p','',id));
    wrap.append(tuya);
    const phones=d.services?.android?.devices||[];
    const android=deviceServiceCard('android',d.services?.android);
    for(const phone of phones)android.append(node('p','',`${phone.serial} · ${phone.state}`));
    if(phones.some(phone=>phone.state==='device')){
      const controls=node('div','device-actions');
      controls.append(action('Phone status',()=>compose('phone status')),action('Read notifications',()=>compose('phone notifications')));
      android.append(controls);
    }
    const wifi=deviceCard('Phone companion over Wi‑Fi',['Pair from your phone’s Camera app. No ADB needed.']);
    wifi.classList.add('device-featured');
    const steps=node('ol','device-steps');
    for(const text of ['Connect your phone and PC to the same trusted Wi-Fi.','Generate a QR code and scan it with your phone’s camera.','Confirm Pair on the phone. Keep Zeno open on the PC.'])steps.append(node('li','',text));
    wifi.append(steps,action('Pair a phone',()=>$('phone-add').click()));
    wrap.prepend(wifi);
    wrap.append(android);
    const services=node('p','device-services-link','Music, Discord, Instagram and other accounts are managed in ');
    const link=node('a','text-link','Connections');link.href='#connections';
    services.append(link);wrap.append(services);
  } catch (error) { errorIn(wrap, error, loadDevices); }
}
$('refresh-devices').addEventListener('click', e => busy(e.currentTarget, 'Refreshing…', loadDevices));
function setDeviceLayout(listMode) {
  $('devices-grid').classList.toggle('list', listMode);
  $('devices-grid-btn').setAttribute('aria-pressed', String(!listMode));
  $('devices-list-btn').setAttribute('aria-pressed', String(listMode));
}
$('devices-grid-btn').addEventListener('click', () => setDeviceLayout(false));
$('devices-list-btn').addEventListener('click', () => setDeviceLayout(true));
let circuitUrl = null;
$('circuit-form').addEventListener('submit', async e => {
  e.preventDefault();
  const out = $('circuit-result'); out.replaceChildren(node('p', 'muted', 'Working out the wiring…'));
  try {
    const r = await api('/api/circuit?q=' + encodeURIComponent($('circuit-q').value.trim()));
    out.replaceChildren();
    if (r.diagram_svg) {
      if (circuitUrl) URL.revokeObjectURL(circuitUrl);
      circuitUrl = URL.createObjectURL(new Blob([r.diagram_svg], {type: 'image/svg+xml'}));
      const img = node('img', 'circuit-svg'); img.src = circuitUrl; img.alt = 'Circuit wiring diagram';
      out.append(img);
    }
    const pre = node('pre', '', (r.wiring || []).map(w => `${w.component}.${w.from} -> ${w.to}${w.note ? ' (' + w.note + ')' : ''}`).join('\n')
      + '\n\n' + (r.warnings || []).map(w => 'Warning: ' + w).join('\n')
      + '\n\n' + (r.sketch || r.detail || ''));
    out.append(pre);
  } catch (error) { out.replaceChildren(node('p', 'inline-error', error.message)); }
});
const SERVICE_LABELS = {
  discord:'Discord bot',instagram:'Instagram',spotify:'Spotify',smart_home:'Home Assistant',
  tuya:'Tuya LAN',android:'Android USB (ADB)',gmail:'Gmail',broker:'Broker (Alpaca)',woocommerce:'WooCommerce'
};
function serviceDetail(st){
  const state=st?.state||'Unverified';
  return st?.detail?`${state} · ${st.detail}`:state;
}
function serviceLink(key,st,label){
  const link=node('a','text-link',label||(st?.state==='Needs setup'?'Set up':st?.state==='Connected'?'View connection':'Fix connection'));
  link.href=`#connections?service=${key}`;
  link.setAttribute('aria-label',`${link.textContent}: ${SERVICE_LABELS[key]}`);
  return link;
}
function deviceServiceCard(key,st){
  const card=deviceCard(SERVICE_LABELS[key],[serviceDetail(st)]);
  const help = {
    smart_home:'Use your Home Assistant address and a long-lived access token. Set up opens the form and instructions.',
    tuya:'For direct LAN access, add the device ID, local IP and key. Setup explains the optional dependency.',
    android:'USB access requires Android platform-tools and an authorized cable connection. Use Wi-Fi pairing for companion chat.'
  };
  if(help[key])card.append(node('p','device-setup-help',help[key]));
  card.append(serviceLink(key,st));
  return card;
}
let activeConnFilter = 'all';
function applyIntegrationsFilter() {
  const searchEl = $('integrations-search');
  const query = searchEl ? searchEl.value.trim().toLowerCase() : '';
  const items = document.querySelectorAll('#service-cards .connection-option');
  for (const el of items) {
    const state = el.dataset.connState || 'setup';
    const label = el.dataset.connLabel || '';
    const matchesState = activeConnFilter === 'all' || state === activeConnFilter;
    const matchesQuery = !query || label.includes(query);
    el.hidden = !(matchesState && matchesQuery);
  }
  const buttons = document.querySelectorAll('[data-conn-filter]');
  for (const btn of buttons) {
    const isActive = btn.dataset.connFilter === activeConnFilter;
    btn.className = isActive ? 'primary compact-btn' : 'secondary compact-btn';
    btn.setAttribute('aria-pressed', isActive ? 'true' : 'false');
  }
}
function bindIntegrationsToolbar() {
  const searchEl = $('integrations-search');
  if (searchEl && !searchEl.dataset.bound) {
    searchEl.dataset.bound = '1';
    searchEl.addEventListener('input', applyIntegrationsFilter);
  }
  for (const btn of document.querySelectorAll('[data-conn-filter]')) {
    if (btn.dataset.bound) continue;
    btn.dataset.bound = '1';
    btn.addEventListener('click', () => {
      activeConnFilter = btn.dataset.connFilter || 'all';
      applyIntegrationsFilter();
    });
  }
}
let connectionLoad = 0;
async function loadServices(selected) {
  bindIntegrationsToolbar();
  const list = $('service-cards'), panel = $('service-detail');
  const current = Object.hasOwn(SERVICE_GUIDES, selected) ? selected : 'discord';
  const request = ++connectionLoad;
  panel.replaceChildren(node('p','muted','Loading connection…'));
  try {
    const data = await api('/api/services/status');
    if (request !== connectionLoad) return;
    list.replaceChildren();
    const badges = {};
    let connectedCount = 0;
    for (const [key,label] of Object.entries(SERVICE_LABELS)) {
      const link = serviceLink(key,data[key],label);
      link.className = 'connection-option';
      const st = String(data[key]?.state || 'Unverified');
      const isLive = /connected|ready|ok|active|live/i.test(st);
      if (isLive) connectedCount++;
      link.dataset.connLabel = String(label).toLowerCase();
      link.dataset.connState = isLive ? 'connected' : 'setup';
      if (key === current) link.setAttribute('aria-current','page');
      const state = node('span','connection-option-state',st);
      badges[key] = state;
      link.append(state);
      list.append(link);
    }
    const totalCount = Object.keys(SERVICE_LABELS).length;
    if ($('integrations-summary')) {
      $('integrations-summary').textContent = `${connectedCount} of ${totalCount} connected`;
    }
    applyIntegrationsFilter();

    const guide = SERVICE_GUIDES[current];
    const heading = node('div','connection-detail-heading');
    const title = node('h2','',SERVICE_LABELS[current]);
    title.tabIndex = -1;
    const badge = node('span','connection-state');
    heading.append(title,badge);
    const result = node('p','connection-result');
    result.setAttribute('role','status');
    const update = status => {
      badge.textContent = badges[current].textContent = status?.state || 'Unverified';
      badge.dataset.state = status?.state || '';
      result.textContent = status?.detail || '';
    };
    update(data[current]);
    const steps = node('ol','connection-steps');
    for (const step of guide.steps) steps.append(node('li','',step));
    const instructions = node('div','connection-guide');
    instructions.append(steps);
    if (guide.link) {
      const link = node('a','text-link',guide.link[0]+' ↗');
      link.href = guide.link[1];
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      instructions.append(link);
    }
    panel.replaceChildren(heading,node('p','connection-about',guide.about),instructions);

    const controls = node('div','connection-actions');
    const test = action('Test connection',async button => {
      button.disabled = true;
      result.textContent = 'Checking access…';
      try {
        update(await busy(button,'Testing…',()=>api('/api/services/test',{service:current},40000)));
        loadRailServices();
      } catch (error) {
        result.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    });
    if (guide.fields) {
      const form = node('form','connection-form');
      const fields = node('div','connection-fields');
      const inputs = [];
      const save = node('button','primary','Save settings');
      save.type = 'submit';
      controls.append(save);
      try {
        const saved = await api('/api/services/setup?service='+encodeURIComponent(current));
        if (request !== connectionLoad) return;
        for (const [name,label,type,hint] of guide.fields) {
          const group = node('label','connection-field');
          const input = node('input');
          input.type = type;
          input.name = name;
          input.autocomplete = type === 'password' ? 'new-password' : 'off';
          input.spellcheck = false;
          if (type !== 'password') input.value = saved.fields[name]?.value || '';
          if (saved.fields[name]?.saved) input.placeholder = 'Saved · enter only to replace';
          group.append(node('span','',label),input);
          if (hint) group.append(node('small','muted',hint));
          fields.append(group);
          inputs.push(input);
        }
        controls.append(action('Clear saved settings',async button=>{
          if(!window.confirm('Clear the values saved for this service on this PC? Environment settings will still apply.'))return;
          try {
            const state=await busy(button,'Clearing…',()=>api('/api/services/setup',{service:current,clear:true}));
            if(request!==connectionLoad)return;
            await loadServices(current);
            $('service-detail').querySelector('[role=status]').textContent=
              state.configured?'Saved values cleared. Other settings still configure this service.':'Saved connection settings cleared.';
            loadRailServices();
          }catch(error){result.textContent=error.message;}
        }));
        form.append(fields,controls);
        form.addEventListener('submit',async event => {
          event.preventDefault();
          const values = Object.fromEntries(inputs.map(input=>[input.name,input.value.trim()]));
          test.disabled = true;
          try {
            await busy(save,'Saving…',async()=>{
              const status = await api('/api/services/setup',{service:current,fields:values});
              for (const input of inputs) {
                if (input.type === 'password' && values[input.name]) {
                  input.value = '';
                  input.placeholder = 'Saved · enter only to replace';
                }
              }
              update(status);
              result.textContent = ['Settings saved on this PC.',status.detail].filter(Boolean).join(' ');
              loadRailServices();
            });
          } catch (error) {
            result.textContent = error.message;
          } finally {
            test.disabled = false;
          }
        });
        panel.append(form);
      } catch (error) {
        if (request !== connectionLoad) return;
        save.remove();
        panel.append(node('p','inline-error',error.message),controls);
      }
    } else {
      panel.append(controls);
    }
    controls.append(test);
    if (current === 'discord') {
      const runtime = node('span','connection-state',`Bot: ${data.discord?.runtime || 'Stopped'}`);
      controls.append(action('Start bot',async button=>{
        try {
          const started = await busy(button,'Starting…',()=>api('/api/services/discord/start',{}));
          result.textContent = started.detail;
          for (let tick=0; tick<12 && request===connectionLoad; tick++) {
            const status = await api('/api/services/status');
            runtime.textContent = `Bot: ${status.discord.runtime}`;
            if (status.discord.runtime !== 'Starting') return;
            await new Promise(resolve=>setTimeout(resolve,1500));
          }
        } catch (error) {
          result.textContent = error.message;
        }
      }),runtime);
    }
    if (guide.note) panel.append(node('p','connection-footnote',guide.note));
    panel.append(result);
    if (selected && activeView === 'connections') {
      title.focus({preventScroll:true});
      panel.scrollIntoView({block:'nearest'});
    }
  } catch (error) {
    if (request === connectionLoad) errorIn(panel,error,()=>loadServices(selected));
  }
}
async function loadAudioDevices() {
  const inSel = $('audio-in'), outSel = $('audio-out');
  if (!inSel || !outSel) return;
  try {
    const d = await api('/api/audio/devices');
    for (const [sel, values, saved] of [[inSel, d.inputs || [], d.selected?.input_device],
                                       [outSel, d.outputs || [], d.selected?.output_device]]) {
      sel.replaceChildren();
      for (const v of values) { const o = node('option', '', v); o.value = v; sel.append(o); }
      if (!values.length) { const o = node('option', '', 'Default'); o.value = 'Default'; sel.append(o); }
      if (values.includes(saved)) sel.value = saved;
    }
    if (d.detail) setError('audio-error', d.detail);
  } catch (error) { setError('audio-error', error.message); }
}
for (const [id, key] of [['audio-in', 'input_device'], ['audio-out', 'output_device']]) {
  $(id).addEventListener('change', async e => {
    setError('audio-error');
    const body = {input_device: $('audio-in').value, output_device: $('audio-out').value};
    try { await api('/api/audio/settings', body); notify('Audio device saved.'); }
    catch (error) { setError('audio-error', error.message); }
  });
}
function outcomeLabel(status) {
  return {cancelled:'Cancelled',clarify:'Needs details',done:'Completed', failed:'Failed', waiting_approval:'Waiting for approval',
          partial:'Partially completed', queued:'Queued', running:'Running', blocked:'Blocked',
          denied:'Denied', interrupted:'Interrupted', unverified:'Unverified'}[status] || 'Unverified';
}

async function checkAttention(){
  const link=$('attention-link');
  if(document.hidden || activeView!=='home')return;
  try{
    const {notice,pulse=[]}=await api('/api/attention');
    const digest=$('quiet-pulse'), items=$('quiet-pulse-items');
    digest.hidden=!pulse.length;
    $('quiet-pulse-count').textContent=pulse.length?String(pulse.length):'';
    items.replaceChildren();
    for(const tip of pulse){
      const row=node('div','studio-row'), target=node('a','',tip.text), dismiss=node('button','secondary','Dismiss');
      target.href='#'+tip.view;
      dismiss.type='button';
      dismiss.addEventListener('click',async()=>{
        try{await api('/api/pulse/dismiss',{id:tip.id});checkAttention();}
        catch(error){notify(error.message);}
      });
      row.append(target,dismiss);items.append(row);
    }
    link.textContent=notice?.text||'';
    link.hidden=!notice||document.body.dataset.state!=='online';
    link.onclick=()=>{if(!notice)return;if(notice.view==='reminders')openDrawer('quick-panel');else location.hash=notice.view;};
  }catch{link.hidden=true;link.textContent='';}
}
async function cancelTurn(event){
  const button=event.currentTarget;
  const id=button.dataset.id, turn=turnLifecycle.find(turn=>turn.id===id), request=chatRequest;
  if(!turn)return;
  try{
    await busy(button,'Stopping…',()=>api('/api/turn/cancel',{id}));
    turnLifecycle=turnLifecycle.filter(turn=>turn.id!==id);
    if(request&&turn.request_id===request.id)finishCancelledChat(request);
    refreshAppState();notify('Request stopped.');
  }catch(error){
    if($('transcript-panel').open)setError('command-error',error.message);
    else notify(error.message);
  }
}
cancelTurnButtons.forEach(button=>button.addEventListener('click',cancelTurn));
$('stop-speaking').addEventListener('click',async()=>{
  try{await api('/api/speech/stop',{});}catch(error){notify(error.message);}
});
async function loadReminders() {
  checkAttention();
  try {
    const {reminders}=await api('/api/reminders');
    $('due-indicator').hidden=!reminders.length;
    $('due-indicator').textContent=reminders.length;
    $('due-reminders').hidden=!reminders.length;
    syncHomeAgenda(reminders);
    setError('reminder-error');
    $('reminder-list').replaceChildren(...reminders.map(reminder=>{
      const row=node('div','item-row');
      row.append(node('p','item-body',reminder.text), action('Dismiss',async button=>{
        try {
          await busy(button,'Dismissing…',()=>api('/api/reminders/ack',{id:reminder.id}));
          await loadReminders();
        } catch (error) {setError('reminder-error',error.message);}
      }));
      return row;
    }));
  } catch (error) {
    $('due-reminders').hidden=false;
    setError('reminder-error',error.message);
  }
}

let toolCatalog=[];
function renderTools() {
  const query=$('tools-filter').value.trim().toLowerCase(), category=$('tool-group').value;
  const list=$('tool-list');
  list.replaceChildren();
  for(const tool of toolCatalog){
    if(category&&tool.group!==category)continue;
    if(query&&!Object.values(tool).some(value=>value.toLowerCase().includes(query)))continue;
    const row=node('article','item-row'), body=node('div','item-body');
    body.append(node('h3','',tool.label),node('p','',tool.result),
                node('code','',tool.example),node('p','muted',tool.requires));
    row.append(body,action('Use',()=>compose(tool.example)));
    list.append(row);
  }
  if(!list.children.length)list.append(node('p','muted','No matching tools.'));
}

async function loadJobs(){
  const list=$('content-jobs');
  try {
    const {jobs}=await api('/api/content/jobs');
    list.replaceChildren();
    for(const job of jobs){
      const row=node('article','item-row'), body=node('div','item-body');
      body.append(node('h3','',job.title),node('p','',outcomeLabel(job.status)+' · '+job.detail),
                  node('p','muted',job.path||job.id));
      row.append(body);list.append(row);
    }
    if(!list.children.length)list.append(node('p','muted','No content jobs in this session.'));
  } catch(error){errorIn(list,error,loadJobs);}
}

async function loadTools() {
  loadJobs();
  try{
    const {tools}=await api('/api/tools');
    toolCatalog=tools;
    const select=$('tool-group'), selected=select.value;
    select.replaceChildren(new Option('All categories',''));
    for(const group of new Set(tools.map(tool=>tool.group)))select.add(new Option(group,group));
    select.value=selected;
    renderTools();
  }catch(error){errorIn($('tool-list'),error,loadTools);}
}

$('tools-filter').addEventListener('input',renderTools);
$('tool-group').addEventListener('change',renderTools);
$('refresh-jobs').addEventListener('click',event=>busy(event.currentTarget,'Refreshing…',loadJobs));
$('cloud-vision').addEventListener('change',async event=>{
  const input=event.currentTarget;
  setError('cloud-vision-error');
  input.disabled=true;
  try{await api('/api/companion/set',{cloud_vision:input.checked});await loadCompanion();}
  catch(error){input.checked=!input.checked;setError('cloud-vision-error',error.message);}
  finally{input.disabled=false;}
});

let sseConnected=false, eventSource=null;
function applyStatusState(status){
  setConnected(true);
  $('facts-count').textContent=new Intl.NumberFormat().format(status.facts||0);
  $('knowledge-count').textContent=new Intl.NumberFormat().format(status.knowledge||0);
  const watchers=status.watchers||[];$('watcher-count').textContent=String(watchers.filter(w=>w.approved).length);
  updateInbox(status.pending_approvals||0);renderWatchers(watchers);
}
function applyCompanionState(status){
  companionSettings={...companionSettings,...(status.settings||{})};
  serverWakeActive=!!status.active;
  syncCompanionButtons();
  const stream=status.streaming||{};
  if(activeView!=='home')presenceStream=stream;
  if($('companion-status'))$('companion-status').textContent=companionSettings.mic_enabled===false?'Microphone off.':status.active
    ? (stream.awake?'Listening now — awake and waiting for your directive.':'Listening in the background for “Hey Zeno”.')
    : (companionSettings.always_listening?'Companion is starting or paused. Choose Enable wake word.':'Enable the wake word to listen in the background.');
  if($('companion-engine'))$('companion-engine').textContent='Ears: '+(stream.engine&&stream.engine!=='none'?stream.engine:'no speech engine')+(status.mode&&status.mode!=='off'?` · ${status.mode}`:'');
  $('companion-heard').textContent=stream.error||stream.speech_error||
    (status.active&&stream.last_wake_check)||'Say “Hey Zeno” followed by a message.';
  $('mic-button').setAttribute('aria-pressed',String(serverWakeActive));
  refreshAppState();
}
function applyMicStream(status){
  presenceStream=status||{};
  refreshAppState();
  const bar=$('mic-level-bar'), text=$('mic-level-text');
  if(!bar||!text||activeView!=='voice')return;
  const pct=Math.min(100,Math.round((status.level||0)*300));
  bar.style.width=pct+'%';
  text.textContent=companionSettings.mic_enabled===false?'Microphone off.':status.active
    ? `Microphone level: ${pct}% · ${status.awake?'awake — listening for your directive':pct>5?'hearing you':'streaming, waiting for speech'} · ${status.engine||'asr'}`
    : (status.available?'Microphone level: companion is paused — turn Always listening on':'Microphone level: streaming unavailable (install sounddevice)');
  if(status.mic_enabled===false)text.textContent='Microphone off.';
  else if(status.error)text.textContent='Microphone stream error: '+status.error;
}
function applyJobsState(jobs){
  const list=$('content-jobs');if(!list||activeView!=='tools')return;
  list.replaceChildren();
  for(const job of jobs||[]){
    const row=node('article','item-row'), body=node('div','item-body');
    body.append(node('h3','',job.title),node('p','',outcomeLabel(job.status)+' · '+job.detail),
                node('p','muted',job.path||job.id));
    row.append(body);list.append(row);
  }
  if(!list.children.length)list.append(node('p','muted','No content jobs in this session.'));
}
function connectEventStream(){
  if(typeof EventSource==='undefined'||!ZENO_TOKEN)return;
  try{
    if(eventSource)eventSource.close();
    eventSource=new EventSource('/api/events?token='+encodeURIComponent(ZENO_TOKEN));
    eventSource.addEventListener('open',()=>{sseConnected=true;});
    eventSource.addEventListener('state',ev=>{
      sseConnected=true;
      try{
        const data=JSON.parse(ev.data||'{}');
        if(data.turns){turnLifecycle=data.turns;refreshAppState();}
        if(data.routing_revision!==undefined && routeRevision!==data.routing_revision)loadRouting();
        if(data.status)applyStatusState(data.status);
        if(data.companion)applyCompanionState(data.companion);
        if(data.mic)applyMicStream(data.mic);
        if(data.jobs)applyJobsState(data.jobs);
      }catch(_){}
    });
    eventSource.addEventListener('error',()=>{sseConnected=false;});
  }catch(_){sseConnected=false;}
}
let modesActiveSuite='business', modesFeedbackTimer=null, modesCardRevealed=false;
function setModesMsg(text, isError=false){
  const el=$('modes-feedback');if(!el)return;
  clearTimeout(modesFeedbackTimer);
  el.textContent=text||'';
  el.hidden=!text;
  el.classList.toggle('is-error',!!isError);
  if(text&&!isError)modesFeedbackTimer=setTimeout(()=>{el.hidden=true;},4500);
}
function modesHeaders(json=false){
  return json?{'Content-Type':'application/json','X-Zeno-Token':ZENO_TOKEN}:{'X-Zeno-Token':ZENO_TOKEN};
}
function setModesTab(tabId){
  document.querySelectorAll('.modes-tab').forEach(btn=>{
    const on=btn.dataset.mtab===tabId;
    btn.setAttribute('aria-selected',on?'true':'false');
  });
  for(const k of ['tools','brain','lab','backup']){
    const panel=$('mpanel-'+k);if(panel)panel.hidden=(k!==tabId);
  }
  if(tabId==='brain')refreshSecondBrain();
  if(tabId==='lab')loadLab();
  if(tabId==='backup')fetch('/api/artifacts',{headers:modesHeaders()}).then(r=>r.json()).then(renderArtifacts).catch(()=>{});
}
function playChime(){
  if(!$('setting-sound-cues')||!$('setting-sound-cues').checked)return;
  try{
    const ctx=new (window.AudioContext||window.webkitAudioContext)();
    const osc=ctx.createOscillator(),gain=ctx.createGain();
    osc.type='sine';osc.frequency.value=660;gain.gain.value=0.04;
    osc.connect(gain);gain.connect(ctx.destination);
    osc.start();osc.stop(ctx.currentTime+0.09);
  }catch(_){}
}
async function loadLab(){
  try{
    const [ins,dec,rec,prof,arts]=await Promise.all([
      fetch('/api/patterns',{headers:modesHeaders()}).then(r=>r.json()).catch(()=>({})),
      fetch('/api/decisions',{headers:modesHeaders()}).then(r=>r.json()).catch(()=>({})),
      fetch('/api/recipes',{headers:modesHeaders()}).then(r=>r.json()).catch(()=>({})),
      fetch('/api/profiles',{headers:modesHeaders()}).then(r=>r.json()).catch(()=>({})),
      fetch('/api/artifacts',{headers:modesHeaders()}).then(r=>r.json()).catch(()=>({}))
    ]);
    renderLabPatterns(ins);renderDecisions(dec);renderRecipes(rec);renderProfiles(prof);renderArtifacts(arts);
  }catch(_){}
}
function renderDoctor(data){
  const sum=$('lab-doctor-summary'),list=$('lab-doctor-list');
  if(sum)sum.textContent=data&&data.summary?`Result: ${data.summary}`:'Could not run doctor check.';
  if(!list)return;
  list.replaceChildren();
  for(const c of (data&&data.checks)||[]){
    const row=node('div','suite-row'),info=node('div','suite-row-main');
    const tag=(c.status||'info').toUpperCase();
    info.append(node('h4','',`[${tag}] ${c.name}`),node('p','muted',c.detail||''));
    row.append(info);list.append(row);
  }
}
function renderRecipes(data){
  const list=$('lab-recipes-list');if(!list)return;
  list.replaceChildren();
  const rows=(data&&data.recipes)||[];
  if(!rows.length){list.append(node('p','muted empty-note','No recipes available.'));return;}
  for(const r of rows){
    const row=node('div','suite-row'),info=node('div','suite-row-main');
    info.append(node('h4','',r.title),node('p','muted',r.description));
    const btn=node('button','secondary compact-btn','Run');
    btn.type='button';
    btn.addEventListener('click',async()=>{
      const out=$('lab-recipe-out');if(out){out.hidden=false;out.textContent='Running '+r.title+'…';}
      const res=await fetch('/api/recipes/run',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({id:r.id})}).then(x=>x.json()).catch(()=>({ok:false,detail:'Request failed.'}));
      if(out)out.textContent=res.ok?(res.report||'Done.'):(res.detail||'Recipe failed.');
    });
    row.append(info,btn);list.append(row);
  }
}
function renderProfiles(data){
  const activeEl=$('lab-profile-active'),list=$('lab-profiles-list');
  const current=data?.current||data?.active;
  if(activeEl)activeEl.textContent=current?(current===data.active?'Current: '+current:
    'Current: '+current+' · Next launch: '+data.active):'';
  if(!list)return;
  list.replaceChildren();
  const rows=(data&&data.profiles)||[];
  for(const p of rows){
    const row=node('div','suite-row'),info=node('div','suite-row-main');
    const suffix=p.slug===current?' (open)':p.active?' (next launch)':'';
    info.append(node('h4','',p.label+suffix),node('p','muted',`${p.slug} · mode ${p.mode}`));
    row.append(info);
    if(!p.active){
      const sw=node('button','secondary compact-btn','Switch');
      sw.type='button';
      sw.addEventListener('click',async()=>{
        const r=await fetch('/api/profiles/use',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({slug:p.slug})}).then(x=>x.json());
        if(r.ok){setModesMsg(`Restart Zeno to open the '${p.slug}' workspace.`);renderProfiles(r.profiles);}
        else setModesMsg(r.error||r.detail||'Switch failed.',true);
      });
      row.append(sw);
    }
    list.append(row);
  }
}
function renderArtifacts(data){
  const list=$('artifacts-list');if(!list)return;
  list.replaceChildren();
  const rows=(data&&data.artifacts)||[];
  if(!rows.length){list.append(node('p','muted empty-note','No generated artifacts yet.'));return;}
  for(const a of rows.slice(0,20)){
    const row=node('div','suite-row'),info=node('div','suite-row-main');
    info.append(node('h4','',a.name),node('p','muted',`${a.ext.toUpperCase()} · ${a.bytes} bytes`));
    row.append(info);list.append(row);
  }
}
function renderLabPatterns(data){
  const el=$('lab-patterns-out');if(!el)return;
  el.replaceChildren();
  const rows=(data&&data.insights)||[];
  if(!rows.length){el.append(node('p','muted empty-note','No patterns yet — log a few deals, trades, or flashcards first.'));return;}
  for(const i of rows){
    const row=node('div','suite-row'),info=node('div','suite-row-main');
    info.append(node('h4','',`[${i.area}] ${i.title}`),node('p','muted',i.detail));
    row.append(info);el.append(row);
  }
}
function renderDecisions(data){
  const list=$('lab-decisions-list');if(!list)return;
  list.replaceChildren();
  const rows=(data&&data.decisions)||[];
  if($('lab-dec-count'))$('lab-dec-count').textContent=rows.length+' logged';
  if(!rows.length){list.append(node('p','muted empty-note','No decisions logged yet.'));return;}
  for(const d of rows.slice(0,12)){
    const row=node('div','suite-row'),info=node('div','suite-row-main');
    info.append(node('h4','',`${d.title} (${d.status})`),node('p','muted',`Review: ${d.review_date||'unset'}${d.actual_outcome?' · Outcome: '+d.actual_outcome:''}`));
    row.append(info);
    if(d.status==='open'){
      const rev=node('button','secondary compact-btn','Review');
      rev.type='button';
      rev.addEventListener('click',async()=>{
        const actual=window.prompt('What actually happened with "'+d.title+'"?');
        if(!actual)return;
        const r=await fetch('/api/decisions/review',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({id:d.id,actual_outcome:actual})}).then(x=>x.json());
        if(r.ok){setModesMsg('Lesson saved to Second Brain.');playChime();loadLab();}
      });
      row.append(rev);
    }
    list.append(row);
  }
}
function setActiveSuitePane(suiteId){
  modesActiveSuite=suiteId;
  document.querySelectorAll('.suite-chip').forEach(btn=>{
    btn.setAttribute('aria-pressed',btn.dataset.suite===suiteId?'true':'false');
  });
  for(const k of ['business','ecommerce','trader','school','student']){
    const pane=$('suite-pane-'+k);if(pane)pane.hidden=(k!==suiteId);
  }
}
function renderModeGuide(cur){
  if(!cur)return;
  if($('mode-active-chip'))$('mode-active-chip').textContent=cur.label+' mode';
  if($('mode-guide-title'))$('mode-guide-title').textContent='Quick guide — '+cur.label+' mode';
  if($('mode-status'))$('mode-status').textContent=cur.tagline||'';
  const stepsEl=$('mode-guide-steps');
  if(stepsEl){
    stepsEl.replaceChildren();
    for(const s of (cur.guide_steps||[]))stepsEl.append(node('li','',s));
  }
  const promptsEl=$('mode-guide-prompts');
  if(promptsEl){
    promptsEl.replaceChildren();
    for(const p of (cur.sample_prompts||[])){
      const chip=node('button','prompt-chip',p);
      chip.type='button';
      chip.title='Try this in chat';
      chip.addEventListener('click',()=>{if(typeof compose==='function')compose(p);else{location.hash='#home';}});
      promptsEl.append(chip);
    }
  }
  if($('report-section-select')&&['business','trader','school','student'].includes(cur.id)){
    $('report-section-select').value=cur.id;
  }
}
function syncGuideToggle(){
  const hidden=localStorage.getItem('zeno_hide_mode_guide')==='1';
  if($('mode-guide-body'))$('mode-guide-body').hidden=hidden;
  if($('mode-guide-toggle')){
    $('mode-guide-toggle').setAttribute('aria-expanded',hidden?'false':'true');
    $('mode-guide-toggle').textContent=hidden?'Show guide':'Hide guide';
  }
}
function buildKpi(label,value){
  const box=node('div','kpi-tile');
  box.append(node('span','kpi-label',label),node('strong','kpi-value',String(value)));
  return box;
}
async function loadModes(keepSuite=false){
  try{
    const [modeRes,sbRes,suiteRes]=await Promise.all([
      fetch('/api/mode',{headers:modesHeaders()}).then(r=>r.json()),
      loadSecondBrainData(),
      fetch('/api/suite',{headers:modesHeaders()}).then(r=>r.json())
    ]);
    const bar=$('mode-buttons');
    const cur=(modeRes.modes||[]).find(x=>x.active);
    if(bar){
      bar.replaceChildren();
      for(const m of (modeRes.modes||[])){
        const card=node('button',m.active?'mode-card is-active':'mode-card');
        card.type='button';
        card.setAttribute('aria-pressed',m.active?'true':'false');
        const head=node('span','mode-card-head');
        head.append(node('strong','',m.label));
        if(m.active)head.append(node('span','mode-card-badge','Active'));
        card.append(head,node('span','mode-card-desc',m.tagline));
        card.addEventListener('click',async()=>{
          const res=await fetch('/api/mode',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({mode:m.id})}).then(r=>r.json());
          if(res.ok){document.body.dataset.mode=m.id;playChime();setModesMsg(m.label+' mode active.');modesCardRevealed=false;loadModes(false);}
          else setModesMsg(res.error||'Could not switch mode.',true);
        });
        bar.append(card);
      }
    }
    if(cur){
      document.body.dataset.mode=cur.id||'default';
      renderModeGuide(cur);
      if(!keepSuite)setActiveSuitePane(['business','trader','school','student'].includes(cur.id)?cur.id:'business');
    }
    syncGuideToggle();
    renderSecondBrain(sbRes);
    renderSuite(suiteRes);
  }catch(_){setModesMsg('Could not load workspace modes.',true);}
}
function secondBrainFilters() {
  const qs=new URLSearchParams();
  for(const [key,id] of [['domain','sb-domain-filter'],['q','sb-query'],['status','sb-status-filter']]){
    const value=$(id).value.trim();
    if(value)qs.set(key,value);
  }
  if($('sb-semantic').checked)qs.set('semantic','1');
  return qs;
}
function loadSecondBrainData(){
  return api('/api/second-brain?'+secondBrainFilters());
}
let sbListRequest=0;
async function refreshSecondBrain({resetGraph=false}={}){
  const request=++sbListRequest;
  if(resetGraph && !$('sb-graph').hidden)showBrainGraph();
  try{
    const result=await loadSecondBrainData();
    if(request!==sbListRequest)return;
    renderSecondBrain(result);
    if(!resetGraph && !$('sb-graph').hidden)showBrainGraph({preserve:true});
  }catch(error){
    if(request===sbListRequest)errorIn($('sb-entries'),error,refreshSecondBrain);
  }
}
function renderSecondBrain(data){
  const list=$('sb-entries');if(!list)return;
  list.replaceChildren();
  const st=(data&&data.stats)||{total:0,links:0,template_count:0,auto_learned:0,manual_count:0};
  if($('sb-count'))$('sb-count').textContent=String(st.total||0);
  if(st.total){
    const summary=node('p','muted empty-note',`${st.auto_learned||0} auto-learned · ${st.manual_count||0} saved by you · ${st.template_count||0} starter templates · ${st.links||0} links`);
    list.append(summary);
  }
  const index=data?.embedding;
  $('sb-semantic-chat').checked=Boolean(data.semantic_chat);
  if(index){
    const label=$('sb-semantic').checked&&$('sb-query').value.trim()
      ?data.semantic?' · related meanings included':index.indexed?' · keyword search only':' · keyword search until notes are indexed':'';
    $('sb-index-status').textContent=index.indexed+' of '+Math.min(index.eligible,index.limit)+' notes indexed locally'+label;
  }
  const entries=(data&&data.entries)||[];
  if(!entries.length){
    list.append(node('p','muted empty-note','No notes in this category yet. Click "+ Save a note or rule" above, or click "Add example templates".'));
    return;
  }
  const labels={business:'Business',trading:'Trading',ecommerce:'Ecommerce',marketing:'Marketing',admin:'School Admin',academics:'Academics',study:'Study',events:'Events',automation:'Automation',general:'General'};
  for(const e of entries){
    const card=node('article','brain-card');
    const meta=node('div','brain-card-meta');
    meta.append(node('span','domain-badge',labels[e.domain]||e.domain));
    if(e.kind&&e.kind!=='note')meta.append(node('span','kind-tag',e.kind));
    if(String(e.source||'').startsWith('chat'))meta.append(node('span','kind-tag','Auto-learned'));
    else if(String(e.source||'')==='framework-template')meta.append(node('span','kind-tag','Starter'));
    if(e.status==='review')meta.append(node('span','kind-tag','Needs review'));
    if(e.status==='archived')meta.append(node('span','kind-tag','Archived'));
    const body=node('div','brain-card-body');
    body.append(node('h4','',e.title),node('p','',String(e.content||'').slice(0,220)));
    const foot=node('div','brain-card-foot');
    foot.append(action('Open note',()=>openBrainNote(e.id),'secondary compact-btn'),
      action('Show in graph',()=>setBrainGraphView(true,e.id),'secondary compact-btn'));
    if(['active','reference'].includes(e.status))foot.append(action('Ask Zeno',()=>askAboutBrainNote(e),'text-button compact-btn'));
    card.append(meta,body,foot);
    list.append(card);
  }
}
function renderSuite(s){
  if(!s)return;
  const ds=s.deal_summary||{total:0,open_value:0,won_value:0,due_today:0};
  const js=s.journal_stats||{total:0,open:0,win_rate_pct:0,net_pnl:0};
  const cs=s.card_stats||{total:0,due:0,mastered:0};
  const kb=$('kpi-business');
  if(kb){kb.replaceChildren(buildKpi('Deals',ds.total),buildKpi('Open pipeline',ds.open_value),buildKpi('Won value',ds.won_value),buildKpi('Due or overdue',ds.due_today));}
  if($('deal-count-label'))$('deal-count-label').textContent=ds.total+' total';
  const deals=$('suite-deals');
  if(deals){
    deals.replaceChildren();
    if(!(s.deals||[]).length)deals.append(node('p','muted empty-note','No deals yet. Open "+ Add deal or lead" below.'));
    for(const d of (s.deals||[]).slice(0,20)){
      const row=node('article','suite-row'),info=node('div','suite-row-main');
      info.append(node('h4','',d.name),node('p','muted',`${d.company||'Independent'} · Value ${d.value} · Due ${d.due_date||'unset'}${d.next_action?' · '+d.next_action:''}`));
      const sel=node('select','inline-select');
      sel.setAttribute('aria-label','Stage for '+d.name);
      for(const st of ['lead','contacted','proposal','won','lost']){
        const opt=new Option(st[0].toUpperCase()+st.slice(1),st,false,d.stage===st);sel.append(opt);
      }
      sel.addEventListener('change',async()=>{
        const stage=sel.value;
        sel.disabled=true;
        try{
          await api('/api/suite/deal/stage',{id:d.id,stage});
          d.stage=stage;setModesMsg(`${d.name} moved to ${stage}.`);loadModes(true);
        }catch(error){sel.value=d.stage;setModesMsg(error.message,true);}
        finally{sel.disabled=false;}
      });
      row.append(info,sel);deals.append(row);
    }
  }
  const kt=$('kpi-trader');
  if(kt){kt.replaceChildren(buildKpi('Trades',js.total),buildKpi('Open',js.open),buildKpi('Win rate',js.win_rate_pct+'%'),buildKpi('Net PnL',js.net_pnl));}
  if($('journal-count-label'))$('journal-count-label').textContent=js.total+' logged';
  const jlist=$('suite-journal');
  if(jlist){
    jlist.replaceChildren();
    if(!(s.journal||[]).length)jlist.append(node('p','muted empty-note','No trades logged yet. Use "+ Log trade" below.'));
    for(const t of (s.journal||[]).slice(0,20)){
      const row=node('article','suite-row'),info=node('div','suite-row-main');
      const pnlTxt=t.pnl!==null&&t.pnl!==undefined?` · PnL ${t.pnl}`:'';
      info.append(node('h4','',`${t.symbol} · ${t.side.toUpperCase()} (${t.status})`),node('p','muted',`Qty ${t.qty} · Entry ${t.entry} · Stop ${t.stop}${t.strategy?' · '+t.strategy:''}${pnlTxt}`));
      row.append(info);
      if(t.status==='open'){
        const closeBtn=node('button','secondary compact-btn','Close');
        closeBtn.type='button';
        closeBtn.addEventListener('click',async()=>{
          const raw=window.prompt('Exit price for '+t.symbol+':');
          if(!raw)return;
          const xp=Number(raw);
          if(!Number.isFinite(xp)||xp<=0){setModesMsg('Enter a positive exit price.',true);return;}
          try{
            const r=await busy(closeBtn,'Saving…',()=>api('/api/suite/journal/close',{id:t.id,exit_price:xp}));
            setModesMsg(`Closed ${t.symbol} (PnL ${r.trade.pnl}).`);loadModes(true);
          }catch(error){setModesMsg(error.message,true);}
        });
        row.append(closeBtn);
      }
      jlist.append(row);
    }
  }
  const notices=s.notices||[];
  if($('notice-count-label'))$('notice-count-label').textContent=notices.length+' saved';
  const nlist=$('suite-notices');
  if(nlist){
    nlist.replaceChildren();
    if(!notices.length)nlist.append(node('p','muted empty-note','No circulars or lesson plans yet.'));
    for(const n of notices.slice(0,20)){
      const row=node('article','suite-row'),info=node('div','suite-row-main');
      info.append(node('h4','',`${n.title}`),node('p','muted',`${n.kind} · To: ${n.audience}`));
      const preview=node('details','notice-preview'), text=node('pre','',n.body);
      preview.append(node('summary','','Read draft'),text);
      info.append(preview);
      const sel=node('select','inline-select');
      sel.setAttribute('aria-label','Status for '+n.title);
      for(const st of ['draft','approved','archived'])sel.append(new Option(st[0].toUpperCase()+st.slice(1),st,false,n.status===st));
      sel.addEventListener('change',async()=>{
        const r=await fetch('/api/suite/notice/status',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({id:n.id,status:sel.value})}).then(x=>x.json());
        if(r.ok){setModesMsg(`Notice #${n.id} marked ${sel.value}.`);loadModes(true);}
      });
      row.append(info,sel);nlist.append(row);
    }
  }
  const ks=$('kpi-student');
  if(ks){ks.replaceChildren(buildKpi('Cards',cs.total),buildKpi('Due now',cs.due),buildKpi('Mastered',cs.mastered),buildKpi('Pending exams',(s.assignments||[]).length));}
  if($('card-due-label'))$('card-due-label').textContent=cs.due+' due';
  const reviewer=$('card-reviewer');
  if(reviewer){
    reviewer.replaceChildren();
    const due=s.cards_due||[];
    if(!due.length){
      reviewer.append(node('p','muted empty-note','All caught up! Add a flashcard below to start active recall.'));
    }else{
      const c=due[0];
      const box=node('div','flashcard-box');
      box.append(node('span','domain-badge',`${c.subject} · Box ${c.box}`),node('h4','',c.question));
      if(modesCardRevealed){
        box.append(node('p','flashcard-answer',c.answer));
        const actions=node('div','flashcard-actions');
        const miss=node('button','secondary compact-btn','Review again');
        miss.type='button';
        miss.addEventListener('click',async()=>{
          await fetch('/api/suite/card/review',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({id:c.id,got_it:false})});
          modesCardRevealed=false;setModesMsg('Moved back to Box 1.');loadModes(true);
        });
        const ok=node('button','primary compact-btn','Got it');
        ok.type='button';
        ok.addEventListener('click',async()=>{
          const r=await fetch('/api/suite/card/review',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({id:c.id,got_it:true})}).then(x=>x.json());
          modesCardRevealed=false;setModesMsg('Moved to Box '+((r.card&&r.card.box)||'')+'.');loadModes(true);
        });
        actions.append(miss,ok);box.append(actions);
      }else{
        const show=node('button','secondary compact-btn','Show answer');
        show.type='button';
        show.addEventListener('click',()=>{modesCardRevealed=true;renderSuite(s);});
        box.append(show);
      }
      reviewer.append(box);
    }
  }
  const alist=$('suite-assignments');
  if($('exam-count-label'))$('exam-count-label').textContent=(s.assignments||[]).length+' pending';
  if(alist){
    alist.replaceChildren();
    if(!(s.assignments||[]).length)alist.append(node('p','muted empty-note','No pending exams or assignments.'));
    for(const a of (s.assignments||[]).slice(0,20)){
      const row=node('article','suite-row'),info=node('div','suite-row-main');
      info.append(node('h4','',`${a.subject} — ${a.title}`),node('p','muted',`Priority: ${a.priority} · Due ${a.due_date||'unset'}`));
      const doneBtn=node('button','secondary compact-btn','Done');
      doneBtn.type='button';
      doneBtn.addEventListener('click',async()=>{
        await fetch('/api/suite/assignment/done',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({id:a.id})});
        setModesMsg('Marked done: '+a.title);loadModes(true);
      });
      row.append(info,doneBtn);alist.append(row);
    }
  }
  const bk=$('suite-backups');
  if(bk){
    bk.replaceChildren();
    if(!(s.backups||[]).length)bk.append(node('p','muted empty-note','No backups yet. Click Create backup now above.'));
    for(const b of (s.backups||[]).slice(0,12)){
      const row=node('div','suite-row');
      row.append(node('span','',b.name),node('span','muted',Math.max(1,Math.round((b.bytes||0)/1024))+' KB'));
      bk.append(row);
    }
  }
}
document.querySelectorAll('.modes-tab').forEach(btn=>btn.addEventListener('click',()=>setModesTab(btn.dataset.mtab)));
document.querySelectorAll('.suite-chip[data-suite]').forEach(btn=>btn.addEventListener('click',()=>setActiveSuitePane(btn.dataset.suite)));
document.querySelectorAll('[data-sb-cat]').forEach(btn=>btn.addEventListener('click',async()=>{
  const val=btn.dataset.sbCat||'';
  if($('sb-domain-filter'))$('sb-domain-filter').value=val;
  document.querySelectorAll('[data-sb-cat]').forEach(b=>b.setAttribute('aria-pressed',b===btn?'true':'false'));
  refreshSecondBrain({resetGraph:true});
}));
if($('mode-guide-toggle'))$('mode-guide-toggle').addEventListener('click',()=>{
  const next=localStorage.getItem('zeno_hide_mode_guide')==='1'?'0':'1';
  localStorage.setItem('zeno_hide_mode_guide',next);syncGuideToggle();
});
$('risk-calc-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const out=$('risk-calc-result');
  try{
    const values={kind:'position',account:$('risk-account').value,risk_pct:$('risk-pct').value,
      entry:$('risk-entry').value,stop:$('risk-stop').value,target:$('risk-target').value||null};
    const r=await busy(ev.submitter,'Calculating…',()=>api('/api/suite/calculate',values));
    const side=r.side==='long'?'Long':'Short';
    const ratio=r.risk_reward===undefined?'':` · Reward/risk ${r.risk_reward}`;
    out.textContent=`${side} · ${r.units} units (position value ${r.position_value}) · Risk ${r.risk_amount} (${r.risk_pct}%)${ratio}`;
  }catch(error){out.textContent=error.message;}
});
const commerceResults={
  profit:r=>`Unit profit ${r.margin.toFixed(2)} · Margin ${r.margin_pct}% · Break-even price ${r.breakeven_price.toFixed(2)}`,
  ads:r=>`${r.est_clicks.toLocaleString()} estimated clicks · ${r.est_impressions.toLocaleString()} estimated impressions`
};
for(const [kind, format] of Object.entries(commerceResults)){
  $(`${kind}-calc-form`).addEventListener('submit',async ev=>{
    ev.preventDefault();
    const output=$(`${kind}-calc-result`);
    try{
      const fields=Object.fromEntries(new FormData(ev.currentTarget));
      const result=await busy(ev.submitter,'Calculating…',()=>api('/api/suite/calculate',{kind,...fields}));
      output.textContent=format(result);
    }catch(error){output.textContent=error.message;}
  });
}
$('store-snapshot-btn').addEventListener('click',async ev=>{
  const output=$('store-snapshot-result');
  try{
    const store=await busy(ev.currentTarget,'Checking…',()=>api('/api/suite/store',undefined,65000));
    output.textContent=`Sample found ${store.processing_orders} processing orders and ${store.out_of_stock} out-of-stock products.`;
  }catch(error){output.textContent=error.message;}
});
if($('sb-search-form'))$('sb-search-form').addEventListener('submit',ev=>{ev.preventDefault();refreshSecondBrain({resetGraph:true});});
if($('sb-domain-filter'))$('sb-domain-filter').addEventListener('change',()=>refreshSecondBrain({resetGraph:true}));
$('sb-status-filter').addEventListener('change',()=>refreshSecondBrain({resetGraph:true}));
$('sb-semantic').addEventListener('change',()=>refreshSecondBrain({resetGraph:true}));
$('sb-semantic-chat').addEventListener('change',async event=>{
  const setting=event.currentTarget;
  try{await api('/api/second-brain/semantic-chat',{enabled:setting.checked});}
  catch(error){setting.checked=!setting.checked;notify(error.message);}
});
$('sb-index').addEventListener('click',async event=>{
  try{
    const data=await busy(event.currentTarget,'Indexing locally…',
      ()=>api('/api/second-brain/index',{},42000));
    await refreshSecondBrain();
    notify(data.count?'Indexed '+data.count+' notes on this PC.':'The local index is up to date.');
  }catch(error){$('sb-index-status').textContent=error.message;}
});
if($('sb-add-form'))$('sb-add-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const payload={domain:$('sb-add-domain').value,kind:$('sb-add-kind').value,title:$('sb-add-title').value.trim(),tags:$('sb-add-tags').value.trim(),content:$('sb-add-content').value.trim()};
  const res=await fetch('/api/second-brain',{method:'POST',headers:modesHeaders(true),body:JSON.stringify(payload)}).then(r=>r.json());
  if(res.ok){ev.target.reset();setModesMsg('Saved to Second Brain.');refreshSecondBrain();}else setModesMsg(res.error||'Could not save.',true);
});
if($('sb-seed-btn'))$('sb-seed-btn').addEventListener('click',async()=>{
  const res=await fetch('/api/second-brain/seed',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({pack:'all'})}).then(r=>r.json());
  setModesMsg(`Loaded ${res.added||0} starter framework(s).`);refreshSecondBrain();
});
if($('report-export-btn'))$('report-export-btn').addEventListener('click',async()=>{
  const sec=($('report-section-select')&&$('report-section-select').value)||'business';
  const res=await fetch('/api/report/export',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({section:sec})}).then(r=>r.json());
  setModesMsg(res.ok?`Report exported: ${res.name||sec}`:(res.error||'Export failed.'),!res.ok);
});
if($('backup-create-btn'))$('backup-create-btn').addEventListener('click',async()=>{
  const res=await fetch('/api/backup/create',{method:'POST',headers:modesHeaders(true),body:'{}'}).then(r=>r.json());
  setModesMsg(res.ok?`Backup created: ${res.name}`:(res.error||'Backup failed.'),!res.ok);loadModes(true);
});
if($('suite-deal-form'))$('suite-deal-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const res=await fetch('/api/suite/deal',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({name:$('deal-name').value,company:$('deal-company').value,value:Number($('deal-value').value||0),due_date:$('deal-due').value,next_action:$('deal-next').value})}).then(r=>r.json());
  if(res.ok){ev.target.reset();setModesMsg('Deal saved.');loadModes(true);}else setModesMsg(res.error||'Could not save deal.',true);
});
if($('suite-journal-form'))$('suite-journal-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const res=await fetch('/api/suite/journal',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({symbol:$('j-symbol').value,side:$('j-side').value,entry:Number($('j-entry').value),stop:Number($('j-stop').value),qty:Number($('j-qty').value),strategy:$('j-strategy').value})}).then(r=>r.json());
  if(res.ok){ev.target.reset();setModesMsg('Trade logged.');loadModes(true);}else setModesMsg(res.error||'Could not log trade.',true);
});
function syncNoticeFields(){
  const lesson=$('notice-kind').value==='lesson';
  $('notice-body-label').textContent=lesson?'Subject':'Details';
  $('notice-body').placeholder=lesson?'Physics':'Date, time, venue, and required action…';
  $('notice-body').maxLength=lesson?120:4000;
  $('notice-duration-field').hidden=!lesson;
  $('notice-duration').disabled=!lesson;
}
$('notice-kind').addEventListener('change',syncNoticeFields);
syncNoticeFields();
$('suite-notice-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const form=ev.currentTarget;
  try{
    await busy(ev.submitter,'Saving…',()=>api('/api/suite/notice',{kind:$('notice-kind').value,title:$('notice-title').value,
      audience:$('notice-audience').value,body:$('notice-body').value,duration:Number($('notice-duration').value)}));
    form.reset();syncNoticeFields();setModesMsg('Draft saved.');loadModes(true);
  }catch(error){setModesMsg(error.message,true);}
});
$('suite-attendance-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const output=$('attendance-result');
  output.textContent='';
  try{
    const result=await busy(ev.submitter,'Summarizing…',()=>api('/api/suite/attendance',{records:$('attendance-rows').value}));
    output.textContent=`${result.attendance_pct}% attendance · ${result.present} present · ${result.late} late · ${result.absent} absent`;
    if(result.ignored)output.textContent+=` · ${result.ignored} invalid row${result.ignored===1?'':'s'} skipped`;
  }catch(error){output.textContent=error.message;}
});
if($('suite-card-form'))$('suite-card-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const res=await fetch('/api/suite/card',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({subject:$('card-subject').value||'General',question:$('card-question').value,answer:$('card-answer').value})}).then(r=>r.json());
  if(res.ok){ev.target.reset();setModesMsg('Flashcard added.');loadModes(true);}else setModesMsg(res.error||'Could not add flashcard.',true);
});
if($('suite-exam-form'))$('suite-exam-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const res=await fetch('/api/suite/assignment',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({subject:$('exam-subject').value||'General',title:$('exam-title').value,due_date:$('exam-due').value,priority:$('exam-priority').value})}).then(r=>r.json());
  if(res.ok){ev.target.reset();setModesMsg('Exam/assignment added.');loadModes(true);}else setModesMsg(res.error||'Could not add item.',true);
});
if($('lab-brief-btn'))$('lab-brief-btn').addEventListener('click',async()=>{
  const r=await fetch('/api/brief',{headers:modesHeaders()}).then(x=>x.json());
  if($('lab-brief-out'))$('lab-brief-out').textContent=r.text||'No briefing available.';
});
if($('lab-patterns-btn'))$('lab-patterns-btn').addEventListener('click',async()=>{
  renderLabPatterns(await fetch('/api/patterns',{headers:modesHeaders()}).then(x=>x.json()));
});
if($('lab-council-form'))$('lab-council-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const out=$('lab-council-out');if(out){out.hidden=false;out.textContent='Consulting Operator, Growth, and Risk…';}
  const r=await fetch('/api/council',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({topic:$('lab-council-topic').value})}).then(x=>x.json());
  if(out)out.textContent=r.ok?r.reply:(r.detail||'Council unavailable.');
});
if($('lab-ingest-form'))$('lab-ingest-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const r=await fetch('/api/ingest/auto',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({text:$('lab-ingest-text').value,subject:$('lab-ingest-subject').value||'General'})}).then(x=>x.json());
  if($('lab-ingest-out'))$('lab-ingest-out').textContent=r.detail||r.error||'Done.';
  if(r.ok){ev.target.reset();playChime();loadModes(true);}
});
if($('lab-dec-form'))$('lab-dec-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const r=await fetch('/api/decisions',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({title:$('dec-title').value,rationale:$('dec-why').value,expected_outcome:$('dec-expected').value,review_date:$('dec-date').value})}).then(x=>x.json());
  if(r.ok){ev.target.reset();setModesMsg('Decision logged.');playChime();loadLab();}
  else setModesMsg(r.error||'Could not save decision.',true);
});
if($('lab-doctor-btn'))$('lab-doctor-btn').addEventListener('click',async()=>{
  if($('lab-doctor-summary'))$('lab-doctor-summary').textContent='Running diagnostics…';
  const r=await fetch('/api/doctor',{headers:modesHeaders()}).then(x=>x.json()).catch(()=>({summary:'Doctor request failed.',checks:[]}));
  renderDoctor(r);
});
if($('lab-profile-form'))$('lab-profile-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const r=await fetch('/api/profiles/create',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({slug:$('profile-slug').value.trim(),label:$('profile-label').value.trim()})}).then(x=>x.json());
  if(r.ok){ev.target.reset();setModesMsg(`Profile '${r.slug}' created.`);renderProfiles(r.profiles);}
  else setModesMsg(r.error||'Could not create profile.',true);
});
if($('lab-define-form'))$('lab-define-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const w=encodeURIComponent($('lab-define-word').value.trim());
  const r=await fetch('/api/utilities/define?word='+w,{headers:modesHeaders()}).then(x=>x.json());
  if($('lab-define-out'))$('lab-define-out').textContent=r.ok?((r.fuzzy?`Did you mean '${r.word}'? `:`${r.word}: `)+r.definition):(r.detail||'Not found.');
});
async function loadLabNews(topic='world'){
  const list=$('lab-news-list');if(!list)return;
  list.replaceChildren(node('p','muted',`Loading ${topic} headlines…`));
  const r=await fetch('/api/utilities/news?topic='+encodeURIComponent(topic),{headers:modesHeaders()}).then(x=>x.json()).catch(()=>({ok:false,detail:'Offline.'}));
  list.replaceChildren();
  if(!r.ok||!(r.items||[]).length){list.append(node('p','muted empty-note',r.detail||'No headlines returned.'));return;}
  for(const item of r.items.slice(0,6)){
    const row=node('div','suite-row'),info=node('div','suite-row-main');
    const url=String(item.link||item.url||'');
    if(/^https?:\/\//i.test(url)){
      const a=node('a','',item.title);
      a.href=url;a.target='_blank';a.rel='noopener noreferrer';
      const h=node('h4');h.append(a);info.append(h);
    }else{
      info.append(node('h4','',item.title));
    }
    const meta=[item.source,item.published].filter(Boolean).join(' · ');
    if(meta)info.append(node('p','muted',meta));
    row.append(info);list.append(row);
  }
}
if($('lab-news-btn'))$('lab-news-btn').addEventListener('click',()=>loadLabNews('world'));
document.querySelectorAll('[data-news-topic]').forEach(btn=>{
  btn.addEventListener('click',()=>loadLabNews(btn.dataset.newsTopic||'world'));
});
if($('lab-briefing-btn'))$('lab-briefing-btn').addEventListener('click',async()=>{
  const out=$('lab-briefing-out');if(!out)return;
  out.hidden=false;out.textContent='Building daily briefing…';
  try{
    const r=await api('/api/briefing');
    out.textContent=(r.text||'No briefing items right now.').trim();
  }catch(err){
    out.textContent=err.message||'Could not load daily briefing.';
  }
});
if($('export-obsidian-btn'))$('export-obsidian-btn').addEventListener('click',async()=>{
  const r=await fetch('/api/export/obsidian',{method:'POST',headers:modesHeaders(true),body:'{}'}).then(x=>x.json());
  if($('export-extra-out'))$('export-extra-out').textContent=r.ok?`Exported ${r.count} Markdown notes to obsidian-vault/.`:(r.error||'Export failed.');
});
if($('export-audio-btn'))$('export-audio-btn').addEventListener('click',async()=>{
  const r=await fetch('/api/utilities/audio-brief',{method:'POST',headers:modesHeaders(true),body:'{}'}).then(x=>x.json());
  if($('export-extra-out'))$('export-extra-out').textContent=r.ok?`Saved ${r.name} (${r.format}).`:(r.detail||r.error||'Audio brief failed.');
  loadLab();
});
if($('export-alpaca-btn'))$('export-alpaca-btn').addEventListener('click',async()=>{
  const r=await fetch('/api/export/jsonl',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({format:'alpaca'})}).then(x=>x.json());
  if($('export-extra-out'))$('export-extra-out').textContent=r.ok?`Exported ${r.count} Q/A pairs to ${r.name}.`:(r.error||'Export failed.');
  loadLab();
});
if($('export-sharegpt-btn'))$('export-sharegpt-btn').addEventListener('click',async()=>{
  const r=await fetch('/api/export/jsonl',{method:'POST',headers:modesHeaders(true),body:JSON.stringify({format:'sharegpt'})}).then(x=>x.json());
  if($('export-extra-out'))$('export-extra-out').textContent=r.ok?`Exported ${r.count} Q/A pairs to ${r.name}.`:(r.error||'Export failed.');
  loadLab();
});
if($('artifacts-refresh-btn'))$('artifacts-refresh-btn').addEventListener('click',async()=>{
  renderArtifacts(await fetch('/api/artifacts',{headers:modesHeaders()}).then(x=>x.json()).catch(()=>({artifacts:[]})));
});
if($('update-check-btn'))$('update-check-btn').addEventListener('click',async()=>{
  const el=$('update-check-status');if(el)el.textContent='Checking GitHub Releases…';
  const r=await fetch('/api/update-check',{headers:modesHeaders()}).then(x=>x.json()).catch(()=>({ok:false,detail:'Could not reach GitHub.'}));
  if(el)el.textContent=r.ok?(r.update_available?`Update available: v${r.latest} (current v${r.current}).`:`Up to date (v${r.current}).`):(r.detail||'Update check failed.');
});
document.querySelectorAll('[data-suite-cmd]').forEach(btn=>{
  btn.addEventListener('click',async()=>{
    const cmd=btn.dataset.suiteCmd;
    const target=$(btn.dataset.suiteTarget);
    if(!cmd||!target)return;
    target.textContent=`Running "${cmd}"…`;
    await busy(btn,'Running…',async()=>{
      try{
        const res=await api('/api/suite/command',{command:cmd});
        const suffix=res.approval_id?`\n\n(Pending approval: ${res.approval_id})`:'';
        target.textContent=(res.output||'Done.')+suffix;
      }catch(err){
        target.textContent=err.message||'Could not run command.';
      }
    });
  });
});
if($('business-quick-cmd-form'))$('business-quick-cmd-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const kind=$('business-quick-cmd-type')?$('business-quick-cmd-type').value:'invoice';
  const arg=$('business-quick-cmd-input')?$('business-quick-cmd-input').value.trim():'';
  const target=$('business-toolkit-result');
  if(!arg||!target)return;
  const cmd=`${kind} ${arg}`;
  target.textContent=`Running "${cmd}"…`;
  try{
    const res=await api('/api/suite/command',{command:cmd});
    target.textContent=res.output||'Done.';
  }catch(err){
    target.textContent=err.message||'Could not run command.';
  }
});
const LANE_LABELS={auto:'Auto',approval:'Ask Me',escalate:'Escalate'};
async function loadAgentsToggleList(){
  const box=$('agents-toggle-list');if(!box)return;
  try{
    const res=await api('/api/agents/state');
    box.replaceChildren();
    for(const a of (res.agents||[])){
      const row=node('div','suite-row');
      const main=node('div','suite-row-main');
      main.append(node('h4','',`${a.name} · ${LANE_LABELS[a.lane]||a.lane}`));
      main.append(node('p','muted',`${a.department} — ${a.mission}`));
      const btn=action(a.enabled?'On':'Off',async()=>{
        try{
          await api('/api/agents/state',{id:a.id,enabled:!a.enabled});
          await loadAgentsToggleList();
          notify(`${a.name} ${a.enabled?'paused':'enabled'}.`);
        }catch(err){notify(err.message||'Could not update specialist.');}
      },a.enabled?'primary compact-btn':'secondary compact-btn');
      if(a.protected){btn.disabled=true;btn.title='Guardian always protects approvals';}
      row.append(main,btn);
      box.append(row);
    }
  }catch(err){
    box.replaceChildren(node('p','muted',err.message||'Could not load specialists.'));
  }
}
function fillBrandProfileForm(p){
  if(!p||!$('bp-org'))return;
  $('bp-org').value=p.org_name||'';
  $('bp-currency').value=p.currency||'USD';
  $('bp-audience').value=p.audience||'';
  $('bp-hours').value=p.working_hours||'09:00-18:00';
  $('bp-offer').value=p.offer||'';
  $('bp-tone').value=p.tone||'dry_wit';
  $('bp-length').value=p.reply_length||'concise';
  $('bp-signature').value=p.signature||'';
  $('bp-escalation').value=p.escalation_rule||'';
  $('bp-adaptive').checked=p.adaptive_enabled!==false;
}
async function loadBrandProfile(){
  if(!$('brand-profile-form'))return;
  try{
    const res=await api('/api/brand-profile');
    fillBrandProfileForm(res.profile||{});
  }catch(_){}
}
if($('brand-profile-form'))$('brand-profile-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const status=$('bp-status');if(status)status.textContent='Saving…';
  try{
    const res=await api('/api/brand-profile',{
      org_name:$('bp-org').value.trim(),
      currency:$('bp-currency').value,
      audience:$('bp-audience').value.trim(),
      working_hours:$('bp-hours').value.trim(),
      offer:$('bp-offer').value.trim(),
      tone:$('bp-tone').value,
      reply_length:$('bp-length').value,
      signature:$('bp-signature').value.trim(),
      escalation_rule:$('bp-escalation').value.trim(),
      adaptive_enabled:$('bp-adaptive').checked
    });
    fillBrandProfileForm(res.profile);
    if(status)status.textContent='Saved to this profile vault.';
  }catch(err){if(status)status.textContent=err.message||'Could not save profile.';}
});
if($('bp-reset-btn'))$('bp-reset-btn').addEventListener('click',async()=>{
  try{
    const res=await api('/api/brand-profile',{action:'reset'});
    fillBrandProfileForm(res.profile);
    if($('bp-status'))$('bp-status').textContent='Reset to defaults.';
  }catch(err){if($('bp-status'))$('bp-status').textContent=err.message||'Reset failed.';}
});
if($('bp-export-btn'))$('bp-export-btn').addEventListener('click',async()=>{
  try{
    const res=await api('/api/brand-profile');
    const blob=new Blob([JSON.stringify(res.profile,null,2)],{type:'application/json'});
    const url=URL.createObjectURL(blob);
    const a=document.createElement('a');a.href=url;a.download='brand_profile.json';a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(err){notify(err.message||'Export failed.');}
});
document.querySelectorAll('[data-home-cmd]').forEach(btn=>{
  btn.addEventListener('click',()=>compose(btn.dataset.homeCmd));
});
const _origLoadArmyForWf=viewLoaders.army;
viewLoaders.army=()=>{if(_origLoadArmyForWf)_origLoadArmyForWf();loadWorkflowsPage();};
let wfBuilderSteps=[{type:'command',command:'followup'},{type:'note',text:'Done: {{last_output}}'}];
let wfActiveTab='flows';
function wfSlugify(s){return String(s||'').toLowerCase().trim().replace(/[^a-z0-9_-]+/g,'-').replace(/^-+|-+$/g,'').slice(0,40);}
function wfStepSummary(s){
  const t=String(s?.type||'command');
  if(t==='command')return s.command||'command';
  if(t==='if_contains')return `if "${s.needle||'...'}"`;
  if(t==='http_request')return `${s.method||'POST'} ${String(s.url||'webhook').replace(/^https?:\/\//,'').slice(0,26)}`;
  if(t==='email')return `email ${s.to||'recipient'}`;
  if(t==='note')return String(s.text||'note').slice(0,26);
  return t;
}
function renderWfPipelineStrip(container,trigger,steps){
  if(!container)return;
  container.replaceChildren();
  const trig=node('span','wf-node',`⚡ ${trigger||'manual'}`);trig.dataset.type='trigger';
  container.append(trig);
  for(const s of (steps||[])){
    container.append(node('span','wf-arrow','→'));
    const pill=node('span','wf-node',`${s.type}: ${wfStepSummary(s)}`);
    pill.dataset.type=s.type||'command';
    container.append(pill);
  }
}
function setWfTab(tab){
  wfActiveTab=tab||'flows';
  document.querySelectorAll('[data-wf-tab]').forEach(btn=>{
    const on=btn.dataset.wfTab===wfActiveTab;
    btn.classList.toggle('is-active',on);
    btn.setAttribute('aria-selected',on?'true':'false');
  });
  document.querySelectorAll('[data-wf-pane]').forEach(pane=>{
    pane.hidden=pane.dataset.wfPane!==wfActiveTab;
  });
}
document.querySelectorAll('[data-wf-tab]').forEach(btn=>btn.addEventListener('click',()=>setWfTab(btn.dataset.wfTab)));
if($('wf-new-btn'))$('wf-new-btn').addEventListener('click',()=>{
  setWfTab('flows');
  const sec=$('wf-builder-section'),nm=$('wf-name');
  if(sec)sec.scrollIntoView({behavior:'smooth',block:'start'});
  if(nm)setTimeout(()=>nm.focus(),150);
});
function renderWfBuilder(){
  const editor=$('wf-steps-editor'),preview=$('wf-builder-preview'),trig=$('wf-trigger');
  renderWfPipelineStrip(preview,trig?trig.value:'manual',wfBuilderSteps);
  if(!editor)return;
  editor.replaceChildren();
  wfBuilderSteps.forEach((step,idx)=>{
    const row=node('div','wf-step-row');
    row.append(node('span','wf-step-idx',`#${idx+1}`));
    const typeSel=document.createElement('select');
    [['command','Command'],['if_contains','If contains'],['http_request','HTTP Webhook'],['email','Email'],['note','Note']].forEach(([val,lbl])=>{
      const opt=document.createElement('option');opt.value=val;opt.textContent=lbl;if(step.type===val)opt.selected=true;typeSel.append(opt);
    });
    typeSel.addEventListener('change',()=>{
      const nt=typeSel.value;
      wfBuilderSteps[idx]=nt==='http_request'?{type:nt,method:'POST',url:'',body:{output:'{{last_output}}'}}
        :nt==='email'?{type:nt,to:'',subject:'ZenO Flow Update',body:'{{last_output}}'}
        :nt==='if_contains'?{type:nt,needle:'',case_sensitive:false}
        :nt==='note'?{type:nt,text:'{{last_output}}'}
        :{type:'command',command:''};
      renderWfBuilder();
    });
    const fields=node('div','wf-step-fields');
    const mkInput=(key,ph,val)=>{
      const inp=document.createElement('input');inp.type='text';inp.placeholder=ph;inp.value=val||'';
      inp.addEventListener('input',()=>{wfBuilderSteps[idx][key]=inp.value;renderWfPipelineStrip(preview,trig?trig.value:'manual',wfBuilderSteps);});
      return inp;
    };
    if(step.type==='command')fields.append(mkInput('command','ZenO command (e.g. followup, briefing, inspect site {{input}})',step.command));
    else if(step.type==='if_contains')fields.append(mkInput('needle','Continue only if previous output contains…',step.needle));
    else if(step.type==='http_request'){
      const mSel=document.createElement('select');mSel.style.maxWidth='96px';
      ['POST','GET'].forEach(m=>{const o=document.createElement('option');o.value=m;o.textContent=m;if((step.method||'POST')===m)o.selected=true;mSel.append(o);});
      mSel.addEventListener('change',()=>{wfBuilderSteps[idx].method=mSel.value;renderWfPipelineStrip(preview,trig?trig.value:'manual',wfBuilderSteps);});
      fields.append(mSel,mkInput('url','https://example.com/webhook',step.url));
    }else if(step.type==='email'){
      fields.append(mkInput('to','To email',step.to),mkInput('subject','Subject',step.subject));
    }else fields.append(mkInput('text','Note text (supports {{input}}, {{last_output}})',step.text));
    const acts=node('div','wf-step-actions');
    const up=node('button','home-mini-btn','↑');up.type='button';up.title='Move up';up.disabled=idx===0;
    up.addEventListener('click',()=>{if(idx>0){[wfBuilderSteps[idx-1],wfBuilderSteps[idx]]=[wfBuilderSteps[idx],wfBuilderSteps[idx-1]];renderWfBuilder();}});
    const dn=node('button','home-mini-btn','↓');dn.type='button';dn.title='Move down';dn.disabled=idx===wfBuilderSteps.length-1;
    dn.addEventListener('click',()=>{if(idx<wfBuilderSteps.length-1){[wfBuilderSteps[idx+1],wfBuilderSteps[idx]]=[wfBuilderSteps[idx],wfBuilderSteps[idx+1]];renderWfBuilder();}});
    const rm=node('button','home-mini-btn','×');rm.type='button';rm.title='Remove step';rm.disabled=wfBuilderSteps.length<=1;
    rm.addEventListener('click',()=>{if(wfBuilderSteps.length>1){wfBuilderSteps.splice(idx,1);renderWfBuilder();}});
    acts.append(up,dn,rm);
    row.append(typeSel,fields,acts);
    editor.append(row);
  });
}
function collectWfBuilderFlow(){
  const name=($('wf-name')?.value||'').trim();
  const id=wfSlugify(($('wf-id')?.value||'').trim()||name||'custom-flow');
  const trigger=$('wf-trigger')?.value||'manual';
  return {id,name:name||id,trigger,steps:wfBuilderSteps.map(s=>({...s}))};
}
if($('wf-trigger'))$('wf-trigger').addEventListener('change',()=>renderWfPipelineStrip($('wf-builder-preview'),$('wf-trigger').value,wfBuilderSteps));
if($('wf-name'))$('wf-name').addEventListener('input',()=>{const idEl=$('wf-id');if(idEl&&!idEl.dataset.touched)idEl.value=wfSlugify($('wf-name').value);});
if($('wf-id'))$('wf-id').addEventListener('input',()=>{$('wf-id').dataset.touched=$('wf-id').value?'1':'';});
if($('wf-add-step'))$('wf-add-step').addEventListener('click',()=>{if(wfBuilderSteps.length<12){wfBuilderSteps.push({type:'command',command:''});renderWfBuilder();}});
if($('wf-builder-reset'))$('wf-builder-reset').addEventListener('click',()=>{
  if($('wf-name'))$('wf-name').value='';
  if($('wf-id')){$('wf-id').value='';$('wf-id').dataset.touched='';}
  if($('wf-trigger'))$('wf-trigger').value='manual';
  wfBuilderSteps=[{type:'command',command:''},{type:'note',text:'{{last_output}}'}];
  renderWfBuilder();
  if($('wf-builder-status'))$('wf-builder-status').textContent='';
});
if($('wf-builder-form'))$('wf-builder-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const st=$('wf-builder-status');if(st)st.textContent='Saving…';
  try{
    const flow=collectWfBuilderFlow();
    await api('/api/flows',{action:'save',flow});
    if(st)st.textContent=`Saved "${flow.name}".`;
    await Promise.all([loadWorkflowsPage(),loadZenoFlows()]);
  }catch(err){if(st)st.textContent=err.message||'Could not save flow.';}
});
if($('wf-json-from-builder'))$('wf-json-from-builder').addEventListener('click',()=>{if($('wf-json-input'))$('wf-json-input').value=JSON.stringify(collectWfBuilderFlow(),null,2);});
if($('wf-json-form'))$('wf-json-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const out=$('wf-run-output');if(out){out.hidden=false;out.textContent='Saving JSON flow…';}
  try{
    const parsed=JSON.parse($('wf-json-input').value);
    await api('/api/flows',{action:'save',flow:parsed});
    if(out)out.textContent=`Saved "${parsed.name||parsed.id}".`;
    await Promise.all([loadWorkflowsPage(),loadZenoFlows()]);
  }catch(err){if(out)out.textContent=err.message||'Invalid JSON.';}
});
async function loadWorkflowsPage(){
  const list=$('wf-flows-list'),tpls=$('wf-templates-list'),runsBox=$('wf-runs-list');
  if(!list)return;
  renderWfBuilder();
  try{
    const res=await api('/api/flows');
    const flows=res.flows||[],templates=res.templates||[],runs=res.runs||[];
    if($('wf-stat-flows'))$('wf-stat-flows').textContent=String(flows.length);
    if($('wf-stat-tpls'))$('wf-stat-tpls').textContent=String(templates.length);
    if($('wf-stat-runs'))$('wf-stat-runs').textContent=String(runs.length);
    list.replaceChildren();
    if(!flows.length){
      list.append(node('p','muted empty-note','No flows saved yet. Build one below or add a starter template.'));
    }else{
      for(const f of flows){
        const card=node('article','wf-card');
        const head=node('div','wf-card-head');
        const left=node('div','');left.append(node('h3','',f.name),node('span','wf-card-id',`${f.id} · ${(f.steps||[]).length} step(s)`));
        const badges=node('div','wf-badges');
        const trust=node('span','home-pill',f.requires_approval?'Ask Me':'Local');
        if(f.requires_approval)trust.dataset.status='waiting_approval';
        else trust.dataset.status='done';
        badges.append(trust);head.append(left,badges);
        const strip=node('div','wf-pipeline');renderWfPipelineStrip(strip,f.trigger||'manual',f.steps||[]);
        const foot=node('div','wf-card-foot');
        const inp=document.createElement('input');inp.type='text';inp.className='wf-input-inline';inp.placeholder='Optional {{input}}';
        const runBtn=action('Run',async()=>{
          const out=$('wf-run-output');if(out){out.hidden=false;out.textContent=`Running "${f.name}"…`;}
          try{
            const r=await api('/api/flows',{action:'run',id:f.id,input:inp.value.trim()});
            if(out)out.textContent=r.output||r.text||JSON.stringify(r,null,2);
            await loadWorkflowsPage();
          }catch(err){if(out)out.textContent=err.message||'Flow failed.';}
        },'primary compact-btn');
        const editBtn=action('Edit',()=>{
          if($('wf-name'))$('wf-name').value=f.name||'';
          if($('wf-id')){$('wf-id').value=f.id||'';$('wf-id').dataset.touched='1';}
          if($('wf-trigger'))$('wf-trigger').value=f.trigger||'manual';
          wfBuilderSteps=(f.steps||[]).map(s=>({...s}));
          if(!wfBuilderSteps.length)wfBuilderSteps=[{type:'command',command:''}];
          renderWfBuilder();
          $('wf-builder-section')?.scrollIntoView({behavior:'smooth',block:'start'});
        },'secondary compact-btn');
        const delBtn=action('Delete',async()=>{
          try{await api('/api/flows',{action:'delete',id:f.id});await Promise.all([loadWorkflowsPage(),loadZenoFlows()]);}
          catch(err){notify(err.message||'Delete failed.');}
        },'secondary compact-btn');
        foot.append(inp,runBtn,editBtn,delBtn);
        card.append(head,strip,foot);list.append(card);
      }
    }
    if(tpls){
      tpls.replaceChildren();
      for(const t of templates){
        const card=node('article','wf-card');
        const head=node('div','wf-card-head');
        const left=node('div','');left.append(node('h3','',t.name),node('span','wf-card-id',t.id));
        const addBtn=action('+ Add',async()=>{
          try{await api('/api/flows',{action:'add_template',template_id:t.id});notify(`Added "${t.name}".`);await Promise.all([loadWorkflowsPage(),loadZenoFlows()]);}
          catch(err){notify(err.message||'Could not add template.');}
        },'secondary compact-btn');
        head.append(left,addBtn);
        const strip=node('div','wf-pipeline');renderWfPipelineStrip(strip,t.trigger||'manual',t.steps||[]);
        card.append(head,strip);tpls.append(card);
      }
    }
    if(runsBox){
      runsBox.replaceChildren();
      if(!runs.length)empty(runsBox,'No flow runs yet','Run a saved flow to see its trace here.','flow');
      else for(const r of runs){
        const row=node('div','item-row'),body=node('div','item-body');
        const label=r.stopped_early?'Stopped early':(r.ok?'Completed':'Failed');
        const dur=Number.isFinite(r.duration_ms)?` · ${r.duration_ms}ms`:'';
        body.append(node('h3','',r.flow_name||r.flow_id||'Flow run'),node('div','item-meta',`${label}${dur} · ${r.at||''} · ${(r.steps||[]).length} step(s)`));
        if((r.steps||[]).length){
          const trace=node('details','agent-trace');
          trace.append(node('summary','',`Step trace (${r.steps.length})`));
          for(const s of r.steps){
            const line=node('div','trace-row');
            const stText=s.stopped?'stopped':(s.ok?'done':'failed');
            line.append(node('span','trace-status '+stText,s.stopped?'Stopped':(s.ok?'Pass':'Fail')),
                        node('span','trace-title',`#${s.step} ${s.type}`),
                        node('span','trace-chip',Number.isFinite(s.ms)?s.ms+'ms':''));
            if(s.output)line.append(node('p','trace-output',s.output));
            trace.append(line);
          }
          body.append(trace);
        }
        row.append(body);runsBox.append(row);
      }
    }
  }catch(err){list.replaceChildren(node('p','muted',err.message||'Could not load flows.'));}
}
const _origLoadModesForTeam=viewLoaders.modes;
viewLoaders.modes=()=>{
  const q=new URLSearchParams(location.hash.split('?')[1]||'');
  const ws=q.get('ws')||((q.get('tab')||q.get('graph'))?'tools':'');
  if(ws)setWsTab(ws);
  if(_origLoadModesForTeam)_origLoadModesForTeam();
  loadAgentsToggleList();loadBrandProfile();loadZenoFlows();loadPhonePA();
};
let paSimSid = 'sim-' + Date.now();
async function loadPhonePA(){
  const log=$('pa-call-log');if(!log)return;
  try{
    const res=await api('/api/phone-pa');
    const s=res.settings||{},r=res.readiness||{};
    if($('pa-mode'))$('pa-mode').value=s.mode||'off';
    if($('pa-owner'))$('pa-owner').value=s.owner_name||'';
    if($('pa-hours'))$('pa-hours').value=s.working_hours||'09:00-18:00';
    if($('pa-owner-phone'))$('pa-owner-phone').value=s.owner_phone||'';
    if($('pa-mode-note')&&r.mode_note)$('pa-mode-note').textContent=r.mode_note;
    if($('pa-ready-pill')){
      $('pa-ready-pill').textContent=r.live_ready?'Live ready':'Simulation ready';
      $('pa-ready-pill').dataset.status=r.live_ready?'done':'waiting_approval';
    }
    if($('pa-disclosure-preview')&&res.disclosure_preview){
      $('pa-disclosure-preview').textContent='Opening line: "'+res.disclosure_preview+'"';
    }
    log.replaceChildren();
    const calls=res.calls||[];
    if(!calls.length){log.append(node('p','muted empty-note','No calls logged yet. Use the simulator above to test your PA.'));return;}
    for(const c of calls){
      const row=node('div','suite-row');
      const main=node('div','suite-row-main');
      main.append(node('h4','',`${c.caller||'Unknown caller'} · ${c.rule||'general'} · ${String(c.urgency||'normal').toUpperCase()}`));
      main.append(node('p','muted',c.summary||`${(c.turns||[]).length} turn(s) · ${c.ended_at||c.started_at||''}`));
      const del=action('Delete',async()=>{
        try{await api('/api/phone-pa',{action:'delete_call',call_sid:c.call_sid});await loadPhonePA();}
        catch(err){notify(err.message||'Could not delete call.');}
      },'secondary compact-btn');
      row.append(main,del);log.append(row);
    }
  }catch(err){log.replaceChildren(node('p','muted',err.message||'Could not load Phone PA.'));}
}
if($('pa-settings-form'))$('pa-settings-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  try{
    await api('/api/phone-pa',{
      action:'save_settings',
      mode:$('pa-mode').value,
      owner_name:$('pa-owner').value.trim(),
      owner_phone:$('pa-owner-phone')?.value.trim()||'',
      working_hours:$('pa-hours').value.trim()
    });
    notify('Phone PA settings saved.');
    await loadPhonePA();
  }catch(err){notify(err.message||'Could not save PA settings.');}
});
if($('pa-sim-form'))$('pa-sim-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const out=$('pa-sim-output');if(out){out.hidden=false;out.textContent='Zeno PA thinking…';}
  try{
    const res=await api('/api/phone-pa',{action:'simulate_turn',call_sid:paSimSid,caller:$('pa-sim-caller')?.value.trim()||'Test caller',text:$('pa-sim-text').value.trim()});
    if(out)out.textContent=`[${res.rule} | ${res.urgency} | ${res.audience}] Zeno: ${res.reply}`;
    $('pa-sim-text').value='';
    if(res.end_call){paSimSid='sim-'+Date.now();await loadPhonePA();}
  }catch(err){if(out)out.textContent=err.message||'Simulation failed.';}
});
if($('pa-test-owner-call'))$('pa-test-owner-call').addEventListener('click',async()=>{
  const out=$('pa-sim-output');if(out){out.hidden=false;out.textContent='Preparing notification call…';}
  try{
    const res=await api('/api/phone-pa',{action:'call_owner',approval_id:'test-1',summary:'Send client quote for $2,500',owner_phone:$('pa-owner-phone')?.value.trim()||''});
    if(out)out.textContent=`[${res.mode||'result'}] ${res.detail||''}\nScript: ${res.script||''}`;
    await loadPhonePA();
  }catch(err){if(out)out.textContent=err.message||'Notification call failed.';}
});
if($('pa-sim-end'))$('pa-sim-end').addEventListener('click',async()=>{
  const out=$('pa-sim-output');
  try{
    const res=await api('/api/phone-pa',{action:'end_call',call_sid:paSimSid});
    if(out){out.hidden=false;out.textContent=res.call?.summary||res.detail||'Call closed.';}
    paSimSid='sim-'+Date.now();
    await loadPhonePA();
  }catch(err){notify(err.message||'Could not end call.');}
});
async function loadZenoFlows(){
  const box=$('zeno-flows-list');if(!box)return;
  try{
    const res=await api('/api/flows');
    box.replaceChildren();
    const flows=res.flows||[];
    if(!flows.length){box.append(node('p','muted empty-note','No flows saved yet. Add a starter template above.'));return;}
    for(const f of flows){
      const row=node('div','suite-row');
      const main=node('div','suite-row-main');
      main.append(node('h4','',`${f.name} · ${f.requires_approval?'Ask Me':'Local'}`));
      main.append(node('p','muted',`${f.id} · ${(f.steps||[]).length} step(s)`));
      const runBtn=action('Run',async()=>{
        const out=$('zeno-flows-output');if(out){out.hidden=false;out.textContent=`Running "${f.name}"…`;}
        try{
          const r=await api('/api/flows',{action:'run',id:f.id,input:''});
          if(out)out.textContent=r.output||r.text||'Done.';
        }catch(err){if(out)out.textContent=err.message||'Flow failed.';}
      },'primary compact-btn');
      const delBtn=action('Delete',async()=>{
        try{await api('/api/flows',{action:'delete',id:f.id});await loadZenoFlows();}
        catch(err){notify(err.message||'Delete failed.');}
      },'secondary compact-btn');
      const tools=node('div','panel-tools');tools.append(runBtn,delBtn);
      row.append(main,tools);box.append(row);
    }
  }catch(err){box.replaceChildren(node('p','muted',err.message||'Could not load flows.'));}
}
document.querySelectorAll('[data-add-flow-tpl]').forEach(btn=>{
  btn.addEventListener('click',async()=>{
    try{
      await api('/api/flows',{action:'add_template',template_id:btn.dataset.addFlowTpl});
      await loadZenoFlows();
      notify('Starter flow added.');
    }catch(err){notify(err.message||'Could not add template.');}
  });
});
if($('zeno-flow-import-form'))$('zeno-flow-import-form').addEventListener('submit',async ev=>{
  ev.preventDefault();
  const out=$('zeno-flows-output');if(out)out.hidden=false;
  try{
    const parsed=JSON.parse($('zeno-flow-json').value);
    await api('/api/flows',{action:'save',flow:parsed});
    $('zeno-flow-import-form').reset();
    await loadZenoFlows();
    if(out)out.textContent=`Saved flow "${parsed.name||parsed.id}".`;
  }catch(err){if(out)out.textContent=err.message||'Invalid flow JSON.';}
});
function syncHomeApprovalsPill(){
  const pill=$('home-approvals-pill'),badge=$('approval-count'),osBadge=$('os-approval-badge');
  if(!badge)return;
  const n=parseInt(badge.textContent,10);
  const show=Number.isFinite(n)&&n>0;
  if(pill){
    if(show){pill.hidden=false;pill.textContent=`Needs your yes: ${n}`;}
    else pill.hidden=true;
  }
  if(osBadge){
    osBadge.hidden=!show;
    osBadge.textContent=show?String(n):'0';
  }
}
function setWsTab(tab){
  const chosen=tab||'team';
  document.querySelectorAll('[data-ws-tab]').forEach(btn=>{
    const on=btn.dataset.wsTab===chosen;
    btn.classList.toggle('is-active',on);
    btn.setAttribute('aria-selected',on?'true':'false');
  });
  document.querySelectorAll('[data-ws-pane]').forEach(pane=>{
    pane.hidden=pane.dataset.wsPane!==chosen;
  });
}
document.querySelectorAll('[data-ws-tab]').forEach(btn=>{
  btn.addEventListener('click',()=>setWsTab(btn.dataset.wsTab));
});
setInterval(()=>{if(!document.hidden&&activeView==='home')syncHomeApprovalsPill();},4000);
queueMicrotask(()=>{renderHomeCalendar();syncHomeApprovalsPill();if(activeView==='modes'){loadAgentsToggleList();loadBrandProfile();}});
queueMicrotask(()=>{route();loadThreads();loadStatus();loadInsights();loadMicStatus();loadWakeService();connectEventStream();fetch('/api/mode',{headers:modesHeaders()}).then(r=>r.json()).then(d=>{if(d&&d.active)document.body.dataset.mode=d.active;}).catch(()=>{});});
setInterval(()=>{if(!document.hidden)loadThreads();},30000);
setInterval(()=>{if(!document.hidden&&!sseConnected){loadStatus();if(activeView==='home')loadReminders();}},30000);
setInterval(()=>{if(!document.hidden&&!sseConnected&&activeView==='tools')loadJobs();},4000);
setInterval(()=>{if(!document.hidden&&activeView==='army')loadArmy();},5000);
setInterval(()=>{if(!document.hidden&&!sseConnected&&activeView==='voice')loadMicLevel();},700);
setInterval(()=>{if(!document.hidden&&!sseConnected)loadCompanion();},3000);
setInterval(()=>{if(!document.hidden&&activeView==='home'&&!chatBusy&&!backendListening)loadConversation();},1800);
setInterval(()=>{if(!sseConnected)pollMicLive();},250);
