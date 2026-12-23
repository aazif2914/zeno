
/* A bounded map of actual links, with a keyboard-accessible list beside it. */
const graph = {focus:null, request:0, data:null, noteRequest:0, editing:null};
const domainColors = ['#8ce8ed','#b5afff','#8ee7b5','#ffca8b','#9ebdff','#ffabc2','#ddca91'];
const brainGraphPath = '/api/second-brain/';
const noteStatus = {active:'Ready to recall',reference:'Starter reference',review:'Needs review',archived:'Archived'};
const brainDetails = $('sb-graph-details');

function askAboutBrainNote(note) {
  compose('Using my saved note #'+note.id+', help me apply it in this situation: ');
}
function setBrainGraphView(enabled,id=null,load=true) {
  $('sb-graph').hidden=!enabled;
  $('sb-entries').hidden=enabled;
  $('sb-notes-toggle').setAttribute('aria-pressed',String(!enabled));
  $('sb-graph-toggle').setAttribute('aria-pressed',String(enabled));
  graph.focus=id;
  graph.request++;
  if(load && enabled)showBrainGraph({preserve:true});
}
function graphStatus(text,isError=false) {
  $('sb-graph-status').textContent=text;
  $('sb-graph-status').classList.toggle('graph-error',isError);
}
async function showBrainGraph({id=null,preserve=false,moveFocus=false}={}) {
  if($('sb-graph').hidden)return;
  const ticket=++graph.request;
  graph.focus=preserve?graph.focus:id;
  const focusId=graph.focus;
  $('sb-graph-home').hidden=focusId===null;
  graphStatus('Loading notes…');
  graph.data=null;
  $('sb-graph-points').replaceChildren();
  brainDetails.replaceChildren();
  paintBrainEdges();
  if(moveFocus)$('sb-graph-status').focus();
  try{
    const qs=secondBrainFilters();
    if(focusId!==null)qs.set('id',focusId);
    const data=await api(brainGraphPath+'graph?'+qs);
    if(ticket!==graph.request || $('sb-graph').hidden)return;
    graph.data=data;
    const noun=data.nodes.length===1?'note':'notes';
    graphStatus(data.nodes.length
      ? data.nodes.length+' '+noun+' · '+data.edges.length+' saved '+(data.edges.length===1?'connection':'connections')
      : 'No notes match these filters. Try another category or save a note.');
    drawBrainMap(data);
    renderBrainDetails(data);
  }catch(error){
    if(ticket===graph.request){
      graphStatus(error.message,true);
      brainDetails.append(action('Try again',()=>showBrainGraph({preserve:true})));
    }
  }
}
function drawBrainMap(data) {
  const layer=$('sb-graph-points');
  const nodes=[...data.nodes].sort((a,b)=>a.domain.localeCompare(b.domain)||a.id-b.id);
  const center=nodes.find(note=>note.id===data.focus);
  const outer=nodes.filter(note=>note!==center);
  const rings=outer.length>12? [outer.slice(0,8),outer.slice(8)] : [outer];
  const domains=[...new Set(nodes.map(note=>note.domain))].sort();
  layer.replaceChildren();
  const add=(note,x,y)=>{
    const selected=note===center;
    const button=action('#'+note.id,()=>showBrainGraph({id:note.id,moveFocus:true}),'brain-map-node');
    button.dataset.noteId=note.id;
    button.style.left=x+'%';
    button.style.top=y+'%';
    button.style.setProperty('--node-color',domainColors[domains.indexOf(note.domain)%domainColors.length]);
    button.setAttribute('aria-label',note.title+' · '+note.domain);
    if(selected)button.setAttribute('aria-current','true');
    button.title=note.title;
    layer.append(button);
  };
  if(center)add(center,50,50);
  rings.forEach((ring,j)=>{
    const inner=rings.length>1&&j===0;
    ring.forEach((note,i)=>{
      const angle=(Math.PI*2*i/ring.length)-Math.PI/2+(inner?.24:0);
      add(note,50+Math.cos(angle)*(inner?22:40),50+Math.sin(angle)*(inner?21:40));
    });
  });
  paintBrainEdges();
}
function paintBrainEdges() {
  const map=$('sb-graph-map'), canvas=$('sb-graph-canvas');
  const {width,height}=map.getBoundingClientRect();
  if(!width||!height)return;
  const dpr=Math.min(window.devicePixelRatio||1,2);
  canvas.width=Math.round(width*dpr);
  canvas.height=Math.round(height*dpr);
  const ctx=canvas.getContext('2d');
  if(!ctx||!graph.data)return;
  ctx.scale(dpr,dpr);
  const points=new Map([...$('sb-graph-points').children].map(el=>[
    Number(el.dataset.noteId),[parseFloat(el.style.left)*width/100,parseFloat(el.style.top)*height/100]
  ]));
  for(const edge of graph.data.edges){
    const start=points.get(edge.from_id), end=points.get(edge.to_id);
    if(!start||!end)continue;
    const [sx,sy]=start,[ex,ey]=end;
    const angle=Math.atan2(ey-sy,ex-sx), offset=18;
    const x=ex-Math.cos(angle)*offset,y=ey-Math.sin(angle)*offset;
    ctx.strokeStyle=graph.data.focus?'#70b7cb':'#3f687e';
    ctx.lineWidth=1.35;
    ctx.beginPath();
    ctx.moveTo(sx,sy);ctx.lineTo(x,y);
    ctx.moveTo(x-7*Math.cos(angle-.47),y-7*Math.sin(angle-.47));
    ctx.lineTo(x,y);
    ctx.lineTo(x-7*Math.cos(angle+.47),y-7*Math.sin(angle+.47));
    ctx.stroke();
  }
}
new ResizeObserver(paintBrainEdges).observe($('sb-graph-map'));

function noteLink(note) {
  return action(note.title,()=>showBrainGraph({id:note.id,moveFocus:true}),'text-button');
}
function renderBrainDetails(data) {
  const focus=data.nodes.find(note=>note.id===data.focus);
  brainDetails.replaceChildren();
  if(!focus){
    if(data.nodes.length)brainDetails.append(node('h4','','Notes in this view'));
    for(const note of data.nodes)brainDetails.append(noteLink(note));
    return;
  }
  brainDetails.append(node('span','domain-badge',focus.domain),node('h4','',focus.title),
    node('p','muted','#'+focus.id+' · '+(noteStatus[focus.status]||focus.status)+' · '+focus.source));
  if(data.preview)brainDetails.append(node('p','',data.preview));
  brainDetails.append(action('Open note',()=>openBrainNote(focus.id)));
  if(['active','reference'].includes(focus.status))brainDetails.append(action('Ask Zeno',()=>askAboutBrainNote(focus),'text-button'));
  brainDetails.append(node('h4','','Saved connections'));
  const links=data.edges.filter(edge=>edge.from_id===focus.id||edge.to_id===focus.id);
  if(!links.length)brainDetails.append(node('p','muted','This note has no saved connections.'));
  for(const edge of links){
    const outgoing=edge.from_id===focus.id;
    const note=data.nodes.find(item=>item.id===(outgoing?edge.to_id:edge.from_id));
    if(!note)continue;
    const row=node('div','brain-connection');
    const relation=edge.relation.replaceAll('_',' ');
    row.append(node('p','muted',outgoing?'Outgoing · '+relation:'Incoming · '+relation),noteLink(note),
      action('Unlink',button=>mutateBrainLink(button,'unlink',edge,focus.id),'text-button'));
    brainDetails.append(row);
  }
  if(data.suggestions.length){
    brainDetails.append(node('h4','','Suggested connections'));
    for(const suggestion of data.suggestions){
      const row=node('div','brain-connection');
      row.append(noteLink(suggestion),node('p','muted','Shared keywords · '+suggestion.terms.join(', ')),
        action('Link notes',button=>mutateBrainLink(button,'link',{
          from_id:focus.id,to_id:suggestion.id,relation:'related_to'
        },focus.id)));
      brainDetails.append(row);
    }
  }
  brainDetails.append(buildBrainLinkForm(focus), buildEntityForm(focus, data.entities||[]));
}

function buildEntityForm(note, assertions) {
  const section=node('details','optional-fields');
  section.append(node('summary','', 'People, projects and other entities'));
  const list=node('div','studio-list');
  for(const item of assertions){
    const row=node('div','brain-connection');
    row.append(node('p','',item.subject+' · '+item.relation.replaceAll('_',' ')+' · '+item.object),
      node('p','muted',item.subject_kind+' → '+item.object_kind+' · Evidence note #'+note.id),
      action('Remove relationship',button=>saveEntity(button,note.id,{action:'remove',id:item.id}),'text-button'));
    list.append(row);
  }
  const form=node('form','studio-form');
  const choice=(name,heading,items)=>{
    const label=node('label','',heading), select=node('select');
    select.name=name;
    for(const item of items){
      const option=node('option','',item.replaceAll('_',' '));option.value=item;select.append(option);
    }
    label.append(select);return label;
  };
  const named=(name,heading)=>{
    const label=node('label','',heading), input=node('input');
    input.name=name;input.required=true;input.maxLength=100;label.append(input);return label;
  };
  const types=['person','project','organization','concept','place'];
  form.append(named('subject','First entity'),choice('subject_kind','First entity type',types),
    choice('relation','Relationship',['related_to','works_on','part_of','depends_on','supports','located_in']),
    named('object','Second entity'),choice('object_kind','Second entity type',types));
  const save=node('button','secondary','Save with this note as evidence');
  save.type='submit';form.append(save);
  form.addEventListener('submit',event=>{
    event.preventDefault();saveEntity(save,note.id,Object.fromEntries(new FormData(form)));
  });
  section.append(list,form);
  return section;
}

async function saveEntity(button,noteId,fields){
  try{
    await busy(button,'Saving…',()=>api(brainGraphPath+'entity',{note_id:noteId,...fields}));
    await showBrainGraph({id:noteId});
    const details=brainDetails.lastElementChild;
    if(details?.tagName==='DETAILS')details.open=true;
  }catch(error){graphStatus(error.message,true);}
}
async function mutateBrainLink(button,verb,payload,id) {
  try{
    await busy(button,'Saving…',()=>api(brainGraphPath+verb,payload));
    if(graph.focus===id){await showBrainGraph({preserve:true,moveFocus:true});}
    notify(verb==='link'?'Connection saved.':'Connection removed.');
  }catch(error){graphStatus(error.message,true);}
}
function buildBrainLinkForm(focus) {
  const form=node('form','brain-link-form studio-form');
  const field=node('input');field.type='search';field.required=true;field.maxLength=200;
  const searchLabel=node('label','','Find a note to link');searchLabel.append(field);
  const find=node('button','secondary','Search notes');find.type='submit';
  const choices=node('div','brain-link-choices');
  choices.setAttribute('aria-live','polite');
  let request=0;
  form.append(node('h4','','Add a connection'),searchLabel,find,choices);
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    const ticket=++request, query=field.value.trim();
    if(!query)return;
    try{
      const found=await busy(find,'Searching…',()=>api('/api/second-brain?q='+encodeURIComponent(query)));
      if(ticket!==request||!form.isConnected)return;
      const notes=found.entries.filter(note=>note.id!==focus.id);
      choices.replaceChildren();
      if(!notes.length){choices.append(node('p','muted','No other matching notes.'));return;}
      const target=node('select'), relationship=node('select');
      for(const note of notes){
        const option=node('option','','#'+note.id+' · '+note.title);
        option.value=note.id;target.append(option);
      }
      for(const value of ['related_to','supports','depends_on','part_of','contrasts_with']){
        const option=node('option','',value.replaceAll('_',' '));
        option.value=value;relationship.append(option);
      }
      const destLabel=node('label','','Link to');destLabel.append(target);
      const relLabel=node('label','','Relationship');relLabel.append(relationship);
      choices.append(destLabel,relLabel,action('Save connection',button=>mutateBrainLink(button,'link',{
        from_id:focus.id,to_id:Number(target.value),relation:relationship.value
      },focus.id)));
    }catch(error){if(ticket===request)choices.replaceChildren(node('p','inline-error',error.message));}
  });
  return form;
}

async function openBrainNote(id) {
  const ticket=++graph.noteRequest;
  try{
    const [result,catalog]=await Promise.all([api(brainGraphPath+'note?id='+id),loadSecondBrainData()]);
    if(ticket!==graph.noteRequest || activeView!=='modes')return;
    graph.editing=result.entry;
    const form=$('sb-edit-form');
    setError('sb-note-error');
    for(const [key,values] of [['domain',catalog.domains],['kind',catalog.kinds]]){
      const field=form.elements.namedItem(key);
      field.replaceChildren(...values.map(value=>{
        const option=node('option','',value);option.value=value;return option;
      }));
    }
    for(const key of ['title','content','tags','domain','kind','status'])form.elements.namedItem(key).value=result.entry[key];
    $('sb-note-source').textContent='Note #'+id+' · '+result.entry.source+' · Updated '+when(result.entry.updated_at);
    if(!$('sb-note-dialog').open)openDrawer('sb-note-dialog');
  }catch(error){notify(error.message);}
}
$('sb-edit-form').addEventListener('submit',async event=>{
  event.preventDefault();
  const entry=graph.editing;
  if(!entry)return;
  setError('sb-note-error');
  try{
    const fields=Object.fromEntries(new FormData(event.currentTarget));
    await busy(event.submitter,'Saving…',()=>api(brainGraphPath+'edit',{
      ...fields,id:entry.id,version:entry.updated_at
    }));
    $('sb-note-dialog').close();
    await refreshSecondBrain();
    notify('Note updated.');
  }catch(error){setError('sb-note-error',error.message);}
});
$('sb-note-delete').addEventListener('click',async event=>{
  const entry=graph.editing;
  if(!entry||!confirm('Delete this note and its connections?'))return;
  try{
    await busy(event.currentTarget,'Deleting…',()=>api(brainGraphPath+'delete',{id:entry.id}));
    $('sb-note-dialog').close();
    if(graph.focus===entry.id)graph.focus=null;
    await refreshSecondBrain();
    notify('Note deleted.');
  }catch(error){setError('sb-note-error',error.message);}
});
$('sb-note-dialog').addEventListener('close',()=>{graph.noteRequest++;graph.editing=null;});
$('sb-graph-status').tabIndex=-1;
$('sb-notes-toggle').addEventListener('click',()=>setBrainGraphView(false));
$('sb-graph-toggle').addEventListener('click',()=>setBrainGraphView(true));
$('sb-graph-home').addEventListener('click',()=>showBrainGraph({moveFocus:true}));

