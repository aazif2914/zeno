let studioRequest=0;
const studioNote=message=>{$('studio-msg').textContent=message;};
function studioItems(container, items, emptyText, makeRow){
  const list=$(container);
  list.replaceChildren();
  if(!items.length)list.append(node('p','muted',emptyText));
  else for(const item of items)list.append(makeRow(item));
}
function studioRow(title){
  const row=node('article','studio-row');
  row.append(node('strong','',title));
  return row;
}
async function studioPost(button, name, body, onResult){
  try{
    const result=await busy(button,'Working…',()=>api('/api/studio/'+name,body));
    if(result.message)studioNote(result.message);
    if(onResult)await onResult(result);
  }catch(error){studioNote(error.message);}
}
function studioRemove(kind,id,label='Remove'){
  return action(label,button=>studioPost(button,'remove',{kind,id},loadStudio));
}
function studioTab(name){
  for(const button of document.querySelectorAll('[data-studio-tab]')){
    button.setAttribute('aria-pressed',String(button.dataset.studioTab===name));
  }
  for(const panel of document.querySelectorAll('[data-studio-panel]'))panel.hidden=panel.dataset.studioPanel!==name;
  if(name!=='desktop'){clearStudioPreview();stopGesture();}
  if(name==='desktop')loadAppUsage();
  if(name==='flowstate')loadFlowState();
  if(name==='space')loadSpaceCleaner();
  if(name!=='sync')$('sync-password').value='';
}
for(const tab of document.querySelectorAll('[data-studio-tab]'))tab.addEventListener('click',()=>studioTab(tab.dataset.studioTab));

const flowForm=$('flow-form');
let flowSelection='', flowSaved=[], flowLoad=0;
const flowKinds={folders:'folder',apps:'app',tabs:'tab'};
const flowLines=value=>value.split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
function flowSelect(item){
  flowSelection=item?.name||'';
  flowForm.reset();
  flowForm.elements.name.value=flowSelection;
  flowForm.elements.name.readOnly=Boolean(item);
  for(const kind of Object.keys(flowKinds))flowForm.elements[kind].value=(item?.[kind]||[]).join('\n');
  flowForm.elements.restore_thread.checked=item?.restore_thread!==false;
  flowForm.elements.tab_window.value=!item||item.tab_window?'window':'default';
  $('flow-open').disabled=!item;
  $('flow-delete').disabled=!item;
  $('flow-results').hidden=true;
  $('flow-status').textContent='';
  renderFlowLibrary();
}
function renderFlowLibrary(){
  const list=$('flow-library');
  list.replaceChildren();
  if(!flowSaved.length)list.append(node('p','muted','Save your first project setup to see it here.'));
  for(const item of flowSaved){
    const button=node('button','flow-card');
    button.type='button';button.setAttribute('aria-pressed',String(item.name===flowSelection));
    const stats=node('span','flow-counts');
    for(const [key,label] of Object.entries(flowKinds)){
      const count=(item[key]||[]).length;
      stats.append(node('span','',`${count} ${label}${count===1?'':'s'}`));
    }
    button.append(node('strong','',item.name),stats);
    button.addEventListener('click',()=>flowSelect(item));list.append(button);
  }
}
async function loadFlowState(){
  const serial=++flowLoad;
  try{
    const data=await api('/api/studio/flowstate');
    if(serial!==flowLoad)return;
    flowSaved=data.snapshots;
    const picker=$('flow-folder-select');
    picker.replaceChildren(new Option('Choose a saved project folder',''),...data.projects.map(p=>new Option(p.name,p.value)));
    $('flow-add-folder').disabled=!data.projects.length;
    renderFlowLibrary();
  }catch(error){$('flow-status').textContent=error.message;}
}
$('flow-new').addEventListener('click',()=>{flowSelect(null);flowForm.elements.name.focus();});
$('flow-add-folder').addEventListener('click',()=>{
  const value=$('flow-folder-select').value;
  const field=flowForm.elements.folders;
  if(value)field.value=[...new Set([...flowLines(field.value),value])].join('\n');
});
flowForm.addEventListener('submit',async event=>{
  event.preventDefault();
  const fields=flowForm.elements;
  const body={name:fields.name.value,restore_thread:fields.restore_thread.checked,tab_window:fields.tab_window.value==='window',overwrite:Boolean(flowSelection)};
  for(const kind of Object.keys(flowKinds))body[kind]=flowLines(fields[kind].value);
  try{
    const {snapshot}=await busy(event.submitter,'Saving…',()=>api('/api/studio/flowstate/save',body));
    await loadFlowState();flowSelect(snapshot);$('flow-status').textContent=`Saved ${snapshot.name}.`;
  }catch(error){$('flow-status').textContent=error.message;}
});
$('flow-open').addEventListener('click',async event=>{
  const name=flowSelection;
  try{
    const result=await busy(event.currentTarget,'Reopening…',()=>api('/api/studio/flowstate/open',{name}));
    const panel=$('flow-results');
    panel.replaceChildren(node('h3','','Reopen results'));
    const list=node('ul','flow-result-list');
    for(const row of result.results){
      const entry=node('li',row.ok?'flow-ok':'flow-failed');
      entry.append(node('strong','',row.kind==='conversation'?'Conversation':row.target),node('span','',row.detail));
      list.append(entry);
    }
    panel.append(list);panel.hidden=false;
    $('flow-status').textContent=result.detail;
    if(result.thread_id!==null)panel.append(action('Open restored conversation',()=>{location.hash=threadHash(result.thread_id);}));
  }catch(error){$('flow-status').textContent=error.message;}
});
$('flow-delete').addEventListener('click',async event=>{
  const name=flowSelection;
  if(!window.confirm(`Remove the saved setup “${name}”?`))return;
  try{
    await busy(event.currentTarget,'Removing…',()=>api('/api/studio/flowstate/delete',{name}));
    await loadFlowState();flowSelect(null);$('flow-status').textContent=`Removed ${name}.`;
  }catch(error){$('flow-status').textContent=error.message;}
});
function editStudioSequence(item){
  const form=$('studio-sequence-form');
  form.reset();
  form.elements.namedItem('id').value=item?.id||'';
  form.elements.namedItem('name').value=item?.name||'';
  form.elements.namedItem('value').value=item?.value||'';
  $('studio-sequence-heading').textContent=item?'Edit sequence':'Build a sequence';
  form.elements.namedItem('name').focus();
}
async function loadSpaceCleaner(){
  try{
    const data=await api('/api/studio/space-cleaner');
    const list=$('space-list');list.replaceChildren();
    for(const f of data.files||[]){
      const row=node('div','item-row');
      const label=node('label','');
      const box=node('input');box.type='checkbox';box.checked=false;
      box.dataset.path=f.path;box.dataset.size=String(f.size);
      label.append(box,node('span','',` ${f.path}`),
        node('span','muted',` · ${(f.size/1e6).toFixed(1)} MB · ${f.age_days}d old`));
      box.addEventListener('change',updateSpaceDeleteState);
      row.append(label);list.append(row);
    }
    if(!(data.files||[]).length)list.append(node('p','muted','Nothing reclaimable older than 14 days over 1 MB.'));
    $('space-status').textContent=data.text||'';
    updateSpaceDeleteState();
  }catch(error){$('space-status').textContent=error.message;}
}
function updateSpaceDeleteState(){
  const any=[...document.querySelectorAll('#space-list input[type=checkbox]')].some(b=>b.checked);
  $('space-delete').disabled=!any;
}
$('space-scan')?.addEventListener('click',async event=>{await busy(event.currentTarget,'Scanning…',()=>loadSpaceCleaner());});
$('space-delete')?.addEventListener('click',async event=>{
  const selected=[...document.querySelectorAll('#space-list input[type=checkbox]:checked')];
  const paths=selected.map(b=>b.dataset.path);
  const sizes={};for(const b of selected)sizes[b.dataset.path]=Number(b.dataset.size);
  if(!window.confirm(`Trash ${paths.length} selected file(s)? This is undoable with undo.`))return;
  try{
    const result=await busy(event.currentTarget,'Trashing…',()=>api('/api/studio/space-cleaner/delete',{paths,sizes}));
    const skipped=(result.results||[]).filter(r=>!r.ok);
    $('space-status').textContent=`Trashed ${result.deleted} file(s).`+(skipped.length?` Skipped ${skipped.length} changed/missing.`:'');
    await loadSpaceCleaner();
  }catch(error){$('space-status').textContent=error.message;}
});
async function loadStudio(){
  const request=++studioRequest;
  try{
    const data=await api('/api/studio');
    if(request!==studioRequest||activeView!=='studio')return;
    if(document.querySelector('[data-studio-tab="flowstate"]').getAttribute('aria-pressed')==='true')loadFlowState();
    $('studio-pending').textContent=data.pending;
    $('studio-due').textContent=data.due;
    const target=$('studio-targets'), current=target.value;
    target.replaceChildren(...data.targets.map(value=>{
      const option=node('option','',value);option.value=value;return option;
    }));
    if(data.targets.includes(current))target.value=current;
    studioItems('studio-projects',data.projects,'No project folders yet.',item=>{
      const row=studioRow(item.name);
      const controls=node('div','studio-actions');
      controls.append(action('Open folder',button=>studioPost(button,'project-open',{id:item.id})),
        action('Show files',button=>studioPost(button,'project-files',{id:item.id},result=>{
          $('studio-project-preview').hidden=false;
          $('studio-project-path').textContent=result.path;
          $('studio-project-tools').replaceChildren(
            action('Prepare code summary',()=>compose('code summary '+result.path)),
            action('Prepare Git status',()=>compose('git check '+result.path)));

          const files=$('studio-project-files');
          files.replaceChildren(...result.files.map(file=>node('li','',file.name+(file.directory?'/':''))));
          if(!result.files.length)files.append(node('li','','This folder is empty.'));
          if(result.more)files.append(node('li','muted','Open the folder to see more files.'));
        })),studioRemove('project',item.id,'Unlink'));
      row.append(node('p','muted',item.value),controls);
      return row;
    });
    studioItems('studio-sequences',data.sequences,'No sequences saved.',item=>{
      const row=studioRow(item.name), controls=node('div','studio-actions');
      const at=node('input');at.type='time';at.value=data.sequence_times[item.id]||'';at.setAttribute('aria-label','Daily time for '+item.name);
      controls.append(action('Request run',button=>studioPost(button,'sequence-run',{id:item.id},async()=>{
        await loadStudio(); loadStatus();
      }),'primary'),action('Edit',()=>editStudioSequence(item)),action('Export',()=>exportStudioSequence(item)),studioRemove('sequence',item.id));
      row.append(node('pre','',item.value),controls);
      const schedule=node('div','studio-actions');
      schedule.append(at,action('Schedule daily',button=>studioPost(button,'sequence-schedule',{id:item.id,value:at.value},loadStudio)));
      if(data.sequence_times[item.id])schedule.append(action('Remove schedule',button=>studioPost(button,'sequence-unschedule',{id:item.id},loadStudio)));
      row.append(schedule);
      return row;
    });
    $('studio-templates').replaceChildren(...data.templates.map(template=>
      action('Use '+template.name,button=>studioPost(button,'template',{id:template.id},async result=>{
        await loadStudio();editStudioSequence(result.item);
      }))
    ));
    studioItems('studio-aliases',data.aliases,'No app shortcuts yet.',item=>{
      const row=studioRow(item.name), controls=node('div','studio-actions');
      controls.append(action('Open '+item.value,button=>studioPost(button,'alias-open',{id:item.id})),studioRemove('alias',item.id));
      row.append(controls);
      return row;
    });
    studioItems('plugin-list',data.plugins||[],'No registered plugins.',item=>{
      const row=studioRow(item.name);
      const controls=node('div','studio-actions');
      controls.append(action('Run in Windows Sandbox',button=>studioPost(button,'plugin-sandbox',
        {id:item.id,runtime:$('plugin-runtime').value},loadStatus)),
        action('Run as your Windows user',button=>studioPost(button,'plugin-run',{id:item.id},loadStatus)),
        studioRemove('plugin',item.id,'Unregister'));
      row.append(node('p','muted',item.value),controls);
      return row;
    });
    studioItems('studio-clips',data.clips,'No saved clips.',item=>{
      const row=studioRow(item.name), controls=node('div','studio-actions');
      controls.append(action('Copy',button=>studioPost(button,'clip-copy',{id:item.id})),studioRemove('clip',item.id));
      row.append(node('pre','',item.value),controls);
      return row;
    });
  }catch(error){if(activeView==='studio')studioNote(error.message);}
}
for(const [formId, actionId] of Object.entries({
  'studio-project-form':'project','studio-sequence-form':'sequence',
  'studio-alias-form':'alias','studio-browser-form':'browser-open'
})){
  $(formId).addEventListener('submit',event=>{
    event.preventDefault();
    const form=event.currentTarget;
    studioPost(event.submitter,actionId,Object.fromEntries(new FormData(form)),async()=>{
      form.reset();
      if(actionId==='sequence')editStudioSequence();
      if(actionId!=='browser-open'){studioNote('Saved.');await loadStudio();}
    });
  });
}
$('studio-sequence-new').addEventListener('click',()=>editStudioSequence());
$('studio-capture-clip').addEventListener('click',event=>studioPost(event.currentTarget,'clip-save',{},async()=>{
  studioNote('Clipboard text saved.');await loadStudio();
}));
$('studio-window').addEventListener('click',event=>studioPost(event.currentTarget,'foreground',{},result=>{
  $('studio-window-title').textContent=result.title||result.detail;
}));
$('studio-screen').addEventListener('click',event=>studioPost(event.currentTarget,'capture',{},result=>{
  if(activeView!=='studio'||document.querySelector('[data-studio-panel="desktop"]').hidden)return;
  $('studio-image').src='data:image/jpeg;base64,'+result.preview;
  $('studio-preview').hidden=false;
}));
function clearStudioPreview(){
  $('studio-preview').hidden=true;
  $('studio-image').removeAttribute('src');
}
$('studio-screen-clear').addEventListener('click',clearStudioPreview);
$('open-dock').addEventListener('click',async()=>{
  if(window.pywebview?.api?.show_compact){
    try{if(!(await window.pywebview.api.show_compact()))throw new Error("The compact dock is unavailable.");}catch(error){notify(error.message);}
  }else{location.hash='dock';}
});
$('dock-main').addEventListener('click',async()=>{
  if(window.pywebview?.api?.show_main){
    try{await window.pywebview.api.show_main();}catch(error){notify(error.message);}
  }else{location.hash='studio';}
});
$('dock-form').addEventListener('submit',async event=>{
  event.preventDefault();
  const input=$('dock-ask'), text=input.value.trim();
  if(!text)return;
  $('dock-reply').textContent='Waiting for Zeno…';
  try{
    const result=await busy(event.submitter,'Sending…',async()=>{
      const {id}=await api('/api/threads/active');
      return api('/api/chat',{text,thread_id:id},120000);
    });
    input.value='';$('dock-reply').textContent=result.reply;
  }catch(error){$('dock-reply').textContent=error.message;}
});

function exportStudioSequence(item){
  const json=JSON.stringify({format:'zeno-sequence-v1',name:item.name,steps:item.value.split('\n')},null,2);
  const url=URL.createObjectURL(new Blob([json],{type:'application/json'}));
  const link=node('a');link.href=url;link.download='zeno-sequence.json';link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
$('studio-pack').addEventListener('change',async event=>{
  const picker=event.currentTarget,file=picker.files[0];
  picker.value='';
  if(!file)return;
  try{
    if(file.size>6000)throw new Error('Choose a sequence pack under 6 KB.');
    const item=(await api('/api/studio/pack-import',{value:await file.text()})).item;
    await loadStudio();
    editStudioSequence(item);
    studioNote('Sequence imported. Review the steps before requesting a run.');
  }catch(error){studioNote(error.message);}
});
function applyStudioTheme(theme){
  document.documentElement.dataset.palette=theme;
  $('studio-theme').value=theme;
}
$('studio-theme').addEventListener('change',async event=>{
  const picker=event.currentTarget;
  try{
    picker.disabled=true;
    const result=await api('/api/studio/appearance',{value:picker.value});
    applyStudioTheme(result.theme);
  }catch(error){applyStudioTheme(document.documentElement.dataset.palette||'original');notify(error.message);}
  finally{picker.disabled=false;}
});
api('/api/studio/appearance').then(({theme})=>applyStudioTheme(theme)).catch(()=>{});

$('kasa-form').addEventListener('submit',async event=>{
  event.preventDefault();
  const button=event.submitter, action=button?.value||'check';
  const value=event.currentTarget.elements.namedItem('value').value.trim();
  const status=$('kasa-status');
  status.textContent='Checking…';
  try{
    const endpoint=action==='check'?'kasa-contact':'kasa-prepare';
    const result=await busy(button,'Working…',()=>api('/api/studio/'+endpoint,{value,on:action==='on'}));
    status.textContent=result.message||result.name+' · '+(result.on?'On':'Off');
    if(result.approval_id)loadStatus();
  }catch(error){status.textContent=error.message;}
});
$('plugin-form').addEventListener('submit',event=>{
  event.preventDefault();
  const form=event.currentTarget;
  studioPost(event.submitter,'plugin-install',Object.fromEntries(new FormData(form)),async()=>{
    form.reset();studioNote('Plugin registered. Request approval before running it.');await loadStudio();
  });
});
const syncCodec=new TextEncoder();
const syncContext=syncCodec.encode('Zeno workspace snapshot v1');
function as64(bytes){
  let value='';
  for(let offset=0;offset<bytes.length;offset+=8192)value+=String.fromCharCode(...bytes.subarray(offset,offset+8192));
  return btoa(value);
}
function from64(text){return Uint8Array.from(atob(text),c=>c.charCodeAt(0));}
async function syncKey(salt){
  const password=$('sync-password').value;
  if(password.length<12)throw new Error('Use a passphrase of at least 12 characters.');
  if(!crypto.subtle)throw new Error('Open Zeno in its local desktop window to encrypt snapshots.');
  const secret=await crypto.subtle.importKey('raw',syncCodec.encode(password),'PBKDF2',false,['deriveKey']);
  return crypto.subtle.deriveKey({name:'PBKDF2',salt,iterations:600000,hash:'SHA-256'},secret,
    {name:'AES-GCM',length:256},false,['encrypt','decrypt']);
}
const syncFolder=()=>$('sync-folder').value.trim();
async function listSyncFiles(){
  const folder=syncFolder(), {files}=await api('/api/studio/sync/list',{folder});
  studioItems('sync-files',files,'No synced Zeno snapshots found.',file=>{
    const row=studioRow(new Date(file.modified*1000).toLocaleString());
    row.append(action('Restore missing items',async button=>{
      try{
        const report=await busy(button,'Restoring…',async()=>{
          const envelope=await api('/api/studio/sync/read',{folder,name:file.name});
          const key=await syncKey(from64(envelope.salt));
          let plain;
          try{
            plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:from64(envelope.iv),additionalData:syncContext},key,from64(envelope.ciphertext));
          }catch(error){throw new Error('The passphrase is incorrect or the snapshot is damaged.');}
          return api('/api/studio/sync/merge',{snapshot:JSON.parse(new TextDecoder().decode(plain))});
        });
        studioNote(`Restored ${report.added} items. Kept ${report.skipped} existing items.`);
        await loadStudio();
      }catch(error){studioNote(error.message);}
    }));
    return row;
  });
}
$('sync-list').addEventListener('click',async event=>{
  try{await busy(event.currentTarget,'Checking…',listSyncFiles);}catch(error){studioNote(error.message);}
});
$('sync-save').addEventListener('click',async event=>{
  try{
    await busy(event.currentTarget,'Encrypting…',async()=>{
      const folder=syncFolder(), salt=crypto.getRandomValues(new Uint8Array(16));
      const iv=crypto.getRandomValues(new Uint8Array(12)),key=await syncKey(salt);
      const body=await api('/api/studio/sync/export',{profile:$('sync-profile').checked});
      const sealed=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:syncContext},key,syncCodec.encode(JSON.stringify(body)));
      const envelope={version:1,salt:as64(salt),iv:as64(iv),ciphertext:as64(new Uint8Array(sealed))};
      await api('/api/studio/sync/write',{folder,envelope});
      await listSyncFiles();
    });
    studioNote('Encrypted snapshot written to the cloud folder.');
  }catch(error){studioNote(error.message);}
});

async function refreshOverlay(){
  try{
    const status=await api('/api/status');
    $('overlay-state').textContent=`${status.pending_approvals} approvals waiting · ${status.facts} saved facts`;
    $('overlay-watch').textContent=`${(status.watchers||[]).filter(watcher=>watcher.approved).length} approved watchers`;
  }catch(error){$('overlay-state').textContent=error.message;}
}
$('open-overlay').addEventListener('click',async()=>{
  try{
    if(window.pywebview?.api?.show_overlay){
      if(!(await window.pywebview.api.show_overlay()))throw new Error('Could not open the overlay.');
    }else{location.hash='overlay';}
  }catch(error){studioNote(error.message);}
});
$('overlay-main').addEventListener('click',()=>{
  if(window.pywebview?.api?.show_main)window.pywebview.api.show_main();
  else location.hash='studio';
});
setInterval(()=>{if(activeView==='overlay'&&!document.hidden)refreshOverlay();},4000);

let gestureStream=null, gestureFrame=0, gestureEpoch=0, gestureLast=0, gestureArmed=false, cursorPending=false;
let gestureRequest=null;
let smoothGesture=null;
function gestureMessage(message){
  const status=$('gesture-status');
  if(status.textContent!==message)status.textContent=message;
}
function releaseGestureCursor(){
  gestureArmed=false;
  $('gesture-arm').textContent='Control Windows cursor for 2 minutes';
  if(window.pywebview?.api?.enable_cursor)window.pywebview.api.enable_cursor(false).catch(()=>{});
}
function stopGesture(){
  gestureEpoch++;
  cancelAnimationFrame(gestureFrame);
  gestureRequest?.abort();
  gestureRequest=null;
  if(gestureStream)for(const track of gestureStream.getTracks())track.stop();
  gestureStream=null;
  $('gesture-video').srcObject=null;
  $('gesture-pane').hidden=true;
  $('gesture-stop').hidden=true;
  $('gesture-start').disabled=false;
  $('gesture-method').disabled=false;
  gestureLast=0;smoothGesture=null;
  releaseGestureCursor();
}
function findGreenMarker(ctx,w,h){
  const data=ctx.getImageData(0,0,w,h).data;
  let hits=0,sx=0,sy=0;
  for(let y=0;y<h;y+=2)for(let x=0;x<w;x+=2){
    const i=(y*w+x)*4,r=data[i],g=data[i+1],b=data[i+2];
    if(g>115&&g>r*1.35&&g>b*1.3){
      sx+=x;sy+=y;hits++;
    }
  }
  return hits>=25&&hits<=1800?{x:sx/hits/w,y:sy/hits/h}:null;
}
function displayGesture(target,ctx,w,h,epoch){
  const finger=$('gesture-method').value==='hand';
  const subject=finger?'Index finger':'Green marker';
  const arm=$('gesture-arm');
  arm.disabled=!target;
  if(!target){
    smoothGesture=null;
    const wasArmed=gestureArmed;
    if(wasArmed)releaseGestureCursor();
    gestureMessage(wasArmed?'Tracking lost. Windows cursor released.':`Looking for your ${subject.toLowerCase()}.`);
    return;
  }
  smoothGesture=smoothGesture?{x:.4*smoothGesture.x+.6*target.x,y:.4*smoothGesture.y+.6*target.y}:target;
  ctx.beginPath();ctx.arc(smoothGesture.x*w,smoothGesture.y*h,9,0,Math.PI*2);ctx.strokeStyle='#aaffbb';ctx.lineWidth=3;ctx.stroke();
  gestureMessage(gestureArmed?`${subject} tracked · Press F8 to release the Windows cursor.`:`${subject} tracked · Preview only.`);
  if(gestureArmed&&!cursorPending){
    cursorPending=true;
    const scale=value=>Math.max(0,Math.min(1,(value-.12)/.76));
    window.pywebview.api.move_cursor(scale(smoothGesture.x),scale(smoothGesture.y)).then(active=>{
      if(!active&&epoch===gestureEpoch)releaseGestureCursor();
    }).catch(()=>{if(epoch===gestureEpoch)releaseGestureCursor();}).finally(()=>{cursorPending=false;});
  }
}
function scanGesture(now){
  if(!gestureStream)return;
  gestureFrame=requestAnimationFrame(scanGesture);
  const video=$('gesture-video');
  if(gestureRequest||now-gestureLast<110||video.readyState<2)return;
  gestureLast=now;
  const epoch=gestureEpoch;
  const canvas=$('gesture-canvas'),w=canvas.width,h=canvas.height,ctx=canvas.getContext('2d',{willReadFrequently:true});
  ctx.setTransform(-1,0,0,1,w,0);ctx.drawImage(video,0,0,w,h);ctx.resetTransform();
  if($('gesture-method').value==='marker'){
    displayGesture(findGreenMarker(ctx,w,h),ctx,w,h,epoch);
    return;
  }
  const request=gestureRequest=new AbortController();
  const frame=canvas.toDataURL('image/jpeg',.75).split(',')[1];
  api('/api/gesture/detect',{frame},3500,request.signal).then(result=>{
    if(epoch===gestureEpoch)displayGesture(result.hand?result:null,ctx,w,h,epoch);
  }).catch(error=>{
    if(epoch!==gestureEpoch)return;
    stopGesture();
    gestureMessage(error.message);
    refreshGestureSetup().catch(()=>{});
  }).finally(()=>{if(gestureRequest===request)gestureRequest=null;});
}
async function refreshGestureSetup(){
  const setup=await api('/api/gesture');
  if($('gesture-method').value==='hand'){
    $('gesture-setup').textContent=setup.detail;
    $('gesture-install').hidden=setup.state!=='model_missing';
  }
  return setup;
}
$('gesture-check').addEventListener('click',async event=>{
  try{await busy(event.currentTarget,'Checking…',refreshGestureSetup);}
  catch(error){$('gesture-setup').textContent=error.message;}
});
$('gesture-install').addEventListener('click',async event=>{
  try{
    await busy(event.currentTarget,'Downloading…',()=>api('/api/gesture/install',{},60000));
    await refreshGestureSetup();
  }catch(error){$('gesture-setup').textContent=error.message;}
});
$('gesture-method').addEventListener('change',()=>{
  const hand=$('gesture-method').value==='hand';
  $('gesture-check').hidden=!hand;
  $('gesture-install').hidden=true;
  gestureMessage('');
  if(hand)refreshGestureSetup().catch(error=>{$('gesture-setup').textContent=error.message;});
  else $('gesture-setup').textContent='Hold a bright green marker against a neutral background.';
});
$('gesture-start').addEventListener('click',async()=>{
  const epoch=++gestureEpoch;
  const hand=$('gesture-method').value==='hand';
  $('gesture-start').disabled=true;
  $('gesture-method').disabled=true;
  $('gesture-stop').hidden=false;
  gestureMessage(hand?'Checking local hand tracking…':'Waiting for camera access…');
  try{
    if(hand){
      const setup=await refreshGestureSetup();
      if(epoch!==gestureEpoch)return;
      if(setup.state!=='ready'){
        stopGesture();gestureMessage('Complete the setup above or choose Green marker.');return;
      }
    }
    if(!navigator.mediaDevices?.getUserMedia)throw new Error('Camera preview requires the local Zeno desktop app or a localhost browser.');
    const stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{width:320,height:240}});
    if(epoch!==gestureEpoch){for(const track of stream.getTracks())track.stop();return;}
    gestureStream=stream;$('gesture-video').srcObject=stream;
    for(const track of stream.getVideoTracks())track.addEventListener('ended',()=>{
      if(epoch===gestureEpoch){stopGesture();gestureMessage('Camera disconnected. Start a new preview to reconnect.');}
    });
    await $('gesture-video').play();
    if(epoch!==gestureEpoch)return;
    $('gesture-pane').hidden=false;$('gesture-stop').hidden=false;
    $('gesture-arm').hidden=!window.pywebview?.api?.enable_cursor;
    $('gesture-arm').disabled=true;
    $('gesture-help').textContent=hand?'Point with an index finger to move the preview dot.':'Move a bright green marker to move the preview dot.';
    if($('gesture-arm').hidden)$('gesture-help').textContent+=' Open the desktop app to control the Windows cursor.';
    gestureFrame=requestAnimationFrame(scanGesture);
  }catch(error){
    if(epoch!==gestureEpoch)return;
    stopGesture();
    const cameraErrors={NotAllowedError:'Camera access was denied. Allow camera access in Windows and in this app.',
      NotFoundError:'No camera was found. Connect a camera and try again.',
      NotReadableError:'The camera is busy or unavailable. Close other camera apps and try again.'};
    gestureMessage(cameraErrors[error.name]||error.message||'Could not start the camera preview.');
  }
});
$('gesture-arm').addEventListener('click',async()=>{
  if(!gestureStream||!smoothGesture)return;
  if(gestureArmed){releaseGestureCursor();return;}
  const epoch=gestureEpoch;
  const button=$('gesture-arm');
  button.disabled=true;
  try{
    const armed=await window.pywebview.api.enable_cursor(true);
    if(epoch!==gestureEpoch||!smoothGesture){if(armed)releaseGestureCursor();return;}
    gestureArmed=armed;
    if(armed)button.textContent='Release Windows cursor';
    else gestureMessage('Windows cursor control is unavailable.');
  }catch(error){gestureMessage('Windows cursor control is unavailable.');}
  finally{button.disabled=!smoothGesture;}
});
$('gesture-stop').addEventListener('click',()=>{stopGesture();gestureMessage('Camera stopped.');});
document.addEventListener('keydown',event=>{
  if(event.key==='F8'&&gestureArmed){releaseGestureCursor();gestureMessage('Windows cursor released.');}
});
document.addEventListener('visibilitychange',()=>{if(document.hidden&&!$('gesture-stop').hidden)stopGesture();});
window.addEventListener('pagehide',stopGesture);

let inspectedWindow = '';
const fillUiaSelect=(id,items,placeholder,value,label)=>{
  $(id).replaceChildren(new Option(placeholder,''),...items.map(item=>new Option(item[label],item[value])));
};
$('uia-window').addEventListener('change',()=>{
  inspectedWindow='';
  fillUiaSelect('uia-button',[],'Choose a button','runtime_id','name');
});
$('uia-refresh').addEventListener('click',async event=>{
  try{
    const data=await busy(event.currentTarget,'Finding…',()=>api('/api/desktop/windows'));
    fillUiaSelect('uia-window',data.windows,'Choose a window','hwnd','title');
    $('uia-window').dispatchEvent(new Event('change'));
    $('uia-status').textContent=data.windows.length?'Select a window to inspect.':'No open windows found.';
  }catch(error){$('uia-status').textContent=error.message;}
});
$('uia-inspect').addEventListener('click',async event=>{
  const id=$('uia-window').value;
  if(!id){$('uia-status').textContent='Choose a window first.';return;}
  try{
    const data=await busy(event.currentTarget,'Inspecting…',()=>api('/api/desktop/buttons?window='+encodeURIComponent(id)));
    if($('uia-window').value!==id)return;
    inspectedWindow=id;
    fillUiaSelect('uia-button',data.buttons,'Choose a button','runtime_id','name');
    $('uia-status').textContent=data.buttons.length?'Choose a button to review.':'This window exposes no available buttons.';
  }catch(error){$('uia-status').textContent=error.message;}
});
$('uia-invoke').addEventListener('click',async event=>{
  const selected=$('uia-button').value;
  if(!inspectedWindow||!selected){$('uia-status').textContent='Inspect a window and choose a button.';return;}
  try{
    const result=await busy(event.currentTarget,'Requesting…',()=>api('/api/desktop/invoke',{
      window:Number(inspectedWindow),runtime_id:selected
    }));
    $('uia-status').textContent=result.detail;
    $('uia-approval').hidden=false;
    loadStatus();
  }catch(error){$('uia-status').textContent=error.message;}
});

function showAppUsage(data){
  $('app-usage-toggle').checked=data.enabled;
  $('app-usage-toggle').disabled=!data.available;
  $('app-usage-status').textContent=!data.available?'Available on Windows.':
    data.enabled?'Tracking active time while Zeno is open.':'Tracking is off.';
  studioItems('app-usage-list',data.apps,'No active time recorded today.',item=>{
    const row=studioRow(item.app);
    row.append(node('span','muted',Math.floor(item.seconds/60)+'m '+(item.seconds%60)+'s'));
    return row;
  });
}
async function loadAppUsage(){
  try{showAppUsage(await api('/api/app-usage'));}
  catch(error){$('app-usage-status').textContent=error.message;}
}
$('app-usage-toggle').addEventListener('change',async event=>{
  const field=event.currentTarget,value=field.checked;
  field.disabled=true;
  try{showAppUsage(await api('/api/app-usage',{enabled:value}));}
  catch(error){field.checked=!value;$('app-usage-status').textContent=error.message;}
  finally{field.disabled=false;}
});
$('app-usage-refresh').addEventListener('click',loadAppUsage);
$('app-usage-clear').addEventListener('click',async event=>{
  if(!confirm('Clear all app usage totals on this PC?'))return;
  try{showAppUsage(await busy(event.currentTarget,'Clearing…',()=>api('/api/app-usage',{clear:true})));}
  catch(error){$('app-usage-status').textContent=error.message;}
});

function googleMessage(message){$('google-workspace-status').textContent=message;}
$('google-workspace-panel').addEventListener('toggle',async event=>{
  if(!event.currentTarget.open)return;
  try{
    const data=await api('/api/google-workspace');
    googleMessage(data.configured?'Access token configured. Choose a service to test.':'Add a token to connect Google Workspace.');
  }catch(error){googleMessage(error.message);}
});
for(const [id,operation] of [['google-token-form','save'],['google-read-form','list'],['google-draft-form','draft']]){
  $(id).addEventListener('submit',async event=>{
    event.preventDefault();
    const form=event.currentTarget, fields=Object.fromEntries(new FormData(form));
    try{
      const data=await busy(event.submitter,'Working…',
        ()=>api('/api/google-workspace',{action:operation,...fields},65000));
      if(operation==='save'){
        form.reset();
        googleMessage('Token saved. Choose a service to verify access.');
      }else if(operation==='draft'){
        $('google-draft-approval').hidden=false;
        googleMessage(data.detail);
        loadStatus();
      }else{
        studioItems('google-workspace-results',data.items,'No items found.',item=>{
          const row=studioRow(item.title);
          row.append(node('span','muted',item.detail));
          return row;
        });
        googleMessage(data.more?'First page shown.':'Read completed.');
      }
    }catch(error){googleMessage(error.message);}
  });
}

let recentSrt=null, translationPoll;
async function readSubtitleJob(jobId,output){
  try{
    const job=await api('/api/everyday/subtitles?id='+encodeURIComponent(jobId));
    output.textContent=job.detail||'Translating locally…';
    if(job.state==='running')translationPoll=setTimeout(()=>readSubtitleJob(jobId,output),1800);
    if(job.state==='done'){
      recentSrt=job.srt;
      $('download-subtitles').hidden=false;
    }
  }catch(error){output.textContent=error.message;}
}
$('download-subtitles').addEventListener('click',()=>{
  if(!recentSrt)return;
  const url=URL.createObjectURL(new Blob([recentSrt],{type:'application/x-subrip'}));
  const link=node('a');link.href=url;link.download='english-subtitles.srt';link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
});
for(const [id,operation] of [['isolated-browser-form',''],['connection-sample-form','speed'],
  ['breach-check-form','breaches'],['subtitle-form','translate'],['skill-draft-form','skill-draft']]){
  $(id).addEventListener('submit',async event=>{
    event.preventDefault();
    const form=event.currentTarget, formData=new FormData(form),out=form.querySelector('pre');
    const fields=Object.fromEntries(formData);
    if(operation==='skill-draft')fields.steps=formData.getAll('steps');
    out.hidden=false;
    out.textContent='Working…';
    try{
      const data=await busy(event.submitter,'Working…',
        ()=>api('/api/everyday',{operation:operation||event.submitter.value,...fields},45000));
      if(operation==='translate'){
        clearTimeout(translationPoll);
        $('download-subtitles').hidden=true;
        recentSrt=null;
        readSubtitleJob(data.id,out);
      }else{
        out.textContent=data.detail+(data.filename?' '+data.filename:'');
        if(operation==='breaches')form.reset();
        if(id==='isolated-browser-form'){
          $('isolated-browser-approval').hidden=!data.approval_id;
          if(data.approval_id)loadStatus();
        }
      }
    }catch(error){out.textContent=error.message;}
  });
}


const ownerProfile=$('owner-profile-form'), ownerWeather=$('owner-weather-form');
const ownerStatus=$('owner-profile-status');
let loadedOwnerName;
function displayWeather(weather){
  ownerStatus.textContent=weather.summary
    ? weather.summary+(weather.fresh?'':' · Snapshot expired. Fetch again to use it.')
    : 'No weather snapshot.';
}
$('owner-profile-panel').addEventListener('toggle',async event=>{
  if(!event.currentTarget.open)return;
  try{
    const data=await api('/api/owner');
    for(const input of ownerProfile.elements)if(input.name)input.value=data.owner[input.name]||'';
    loadedOwnerName=data.owner.name||'';
    ownerWeather.elements.city.value=data.weather.city||'';
    displayWeather(data.weather);
  }catch(error){ownerStatus.textContent=error.message;}
});
ownerProfile.addEventListener('submit',async event=>{
  event.preventDefault();
  const fields=Object.fromEntries(new FormData(ownerProfile));
  try{
    const data=await busy(event.submitter,'Saving…',()=>api('/api/owner',{
      action:'profile',...fields,original_name:loadedOwnerName
    }));
    loadedOwnerName=data.owner.name||'';
    ownerProfile.elements.name.value=loadedOwnerName;
    ownerStatus.textContent='Owner profile saved.';
    loadWelcome();
  }catch(error){ownerStatus.textContent=error.message;}
});
ownerWeather.addEventListener('submit',async event=>{
  event.preventDefault();
  try{
    const data=await busy(event.submitter,'Working…',()=>api('/api/owner',{
      action:event.submitter.value, city:ownerWeather.elements.city.value
    },45000));
    displayWeather(data.weather);
  }catch(error){ownerStatus.textContent=error.message;}
});
async function showDailyMemory(){
  const form=$('daily-memory-form'), status=$('daily-memory-status');
  try{
    const {day,count,threads,items}=await api('/api/memory/day?day='+encodeURIComponent(form.elements.day.value));
    form.elements.day.value=day;
    status.textContent=count===1?'1 exchange in '+threads+' conversation.'
      :count+' exchanges across '+threads+' conversations.';
    studioItems('daily-memory-items',items,'No saved conversation that day.',item=>{
      const row=studioRow(item.text);
      row.append(node('span','muted',new Date(item.at*1000).toLocaleTimeString([],{
        hour:'numeric',minute:'2-digit'
      })+(item.status?' · '+item.status:'')));
      return row;
    });
  }catch(error){status.textContent=error.message;}
}
$('daily-memory-form').addEventListener('submit',event=>{event.preventDefault();showDailyMemory();});
$('daily-memory-panel').addEventListener('toggle',event=>{if(event.currentTarget.open)showDailyMemory();});
