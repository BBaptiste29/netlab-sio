'use strict';
const $=id=>document.getElementById(id), C=NetCore, esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icons={pc:'▣',switch:'▤',server:'▥',router:'⇄'}, labels={pc:'Poste client',switch:'Switch L2',server:'Serveur',router:'Routeur L3'};
let graph=C.initial(),selected={type:'node',id:'sw1'},highlight=[],page='topologie',template='cisco',generated=null,scan=null,polling=null,lab=null;
try{const saved=localStorage.getItem('netlab-graph');if(saved)graph=C.validateGraph(JSON.parse(saved));}catch{toast('Le projet sauvegardé est invalide : ouverture du lab initial.');}
function toast(s){$('toast').textContent=s;$('toast').classList.add('show');clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('toast').classList.remove('show'),4500);}
function safe(fn){try{fn();}catch(e){toast(e.message);}}
function save(){try{localStorage.setItem('netlab-graph',JSON.stringify(graph));$('saved-label').textContent='Enregistré dans ce navigateur';}catch{$('saved-label').textContent='Stockage indisponible — exporter le lab';}}
function download(name,text,type='text/plain'){const u=URL.createObjectURL(new Blob([text],{type})),a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}
const titles={topologie:['Votre réseau, en clair.','Construisez votre lab et suivez le chemin de vos paquets.','Topologie'],scripts:['De l’intention à la configuration.','Des scripts lisibles, paramétrés et prêts à tester dans votre lab.','Atelier de scripts'],labs:['La théorie passe à la pratique.','Diagnostiquez, expérimentez et validez vos acquis.','Travaux pratiques'],scan:['Découvrez votre infrastructure.','Un inventaire local pour observer les équipements qui répondent.','Découverte réseau']};
function navigate(p){if(!titles[p])p='topologie';page=p;document.querySelectorAll('.page').forEach(n=>n.hidden=n.id!=='page-'+p);document.querySelectorAll('.nav').forEach(n=>{const active=n.dataset.page===p;n.classList.toggle('active',active);n.setAttribute('aria-current',active?'page':'false');});$('page-title').textContent=titles[p][0];$('page-description').textContent=titles[p][1];$('crumb').textContent=titles[p][2];$('page-actions').hidden=p!=='topologie';history.replaceState(null,'','#'+p);}
document.querySelectorAll('.nav').forEach(n=>n.onclick=()=>navigate(n.dataset.page));
$('help-btn').onclick=()=>$('help-dialog').showModal();$('help-close').onclick=()=>$('help-dialog').close();

function renderGraph(){
  const svg=$('topology');let out='';
  for(const l of graph.links){const a=graph.nodes.find(n=>n.id===l.a),b=graph.nodes.find(n=>n.id===l.b),active=highlight.some((id,i)=>i>0&&((highlight[i-1]===l.a&&id===l.b)||(highlight[i-1]===l.b&&id===l.a)));
    out+=`<g class="svg-link" data-link="${esc(l.id)}" tabindex="0" role="button" aria-label="Configurer la liaison ${esc(a.name)} vers ${esc(b.name)}"><line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="transparent" stroke-width="20"/><line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="${!l.enabled?'#dfbbc1':active?'#6ba794':'#b6aecb'}" stroke-width="${active?4:2}" ${!l.enabled?'stroke-dasharray="6 6"':''}/><rect x="${(a.x+b.x)/2-39}" y="${(a.y+b.y)/2-9}" width="78" height="18" rx="5" fill="#fcfcff"/><text x="${(a.x+b.x)/2}" y="${(a.y+b.y)/2+3}" text-anchor="middle" font-size="9" fill="#9990af">${l.mode==='trunk'?'TRUNK':`VLAN ${l.vlans[0]}`}${!l.enabled?' · OFF':''}</text></g>`;
  }
  for(const n of graph.nodes){const color=n.vlan===20?'#369b90':'#8270c9',chosen=selected.type==='node'&&selected.id===n.id;
    out+=`<g class="svg-node" data-node="${esc(n.id)}" tabindex="0" role="button" aria-label="Configurer ${esc(n.name)}" opacity="${n.enabled?1:.45}"><rect class="node-box" x="${n.x-35}" y="${n.y-35}" width="70" height="70" rx="17" fill="white" stroke="${chosen?'#a893e7':'#e1dced'}" stroke-width="${chosen?2:1.5}"/><text x="${n.x}" y="${n.y+12}" text-anchor="middle" fill="${color}" font-size="38">${icons[n.kind]}</text><circle cx="${n.x+27}" cy="${n.y+28}" r="5" fill="${n.enabled?'#57ae93':'#c2c4ce'}" stroke="white" stroke-width="2"/><text class="svg-label" x="${n.x}" y="${n.y+56}" text-anchor="middle" font-size="11" font-weight="600" fill="#596079">${esc(n.name)}</text><text class="svg-label" x="${n.x}" y="${n.y+73}" text-anchor="middle" font-size="10" fill="#a0a4b3">${esc(n.address)}</text></g>`;
  }
  svg.innerHTML=out;
  svg.querySelectorAll('[data-node],[data-link]').forEach(el=>{const choose=()=>{selected={type:el.dataset.node?'node':'link',id:el.dataset.node||el.dataset.link};renderGraph();renderInspector();};el.onclick=choose;el.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();choose();}};});
  $('stat-nodes').textContent=graph.nodes.length;$('stat-links').textContent=graph.links.filter(l=>l.enabled).length;$('stat-vlans').textContent=new Set(graph.nodes.map(n=>n.vlan)).size;
  const prevA=$('ping-source').value,prevB=$('ping-target').value,hosts=graph.nodes.filter(n=>['pc','server'].includes(n.kind));
  for(const id of ['ping-source','ping-target'])$(id).innerHTML=hosts.map(n=>`<option value="${esc(n.id)}">${esc(n.name)}</option>`).join('');
  if(hosts.some(n=>n.id===prevA))$('ping-source').value=prevA;if(hosts.some(n=>n.id===prevB))$('ping-target').value=prevB;else if(hosts[1])$('ping-target').value=hosts[1].id;
}
const field=(id,label,value,placeholder='')=>`<label>${esc(label)}<input id="${id}" value="${esc(value??'')}" placeholder="${esc(placeholder)}" autocomplete="off"></label>`;
function renderInspector(){const box=$('inspector-body');
  if(selected.type==='link'){
    const l=graph.links.find(l=>l.id===selected.id);if(!l){selected={type:'node',id:graph.nodes[0]?.id};return renderInspector();}
    box.innerHTML=`<div class="selected-node"><span class="stat-icon violet">⌁</span><div><strong>Liaison ${esc(l.id)}</strong><small>Configurer le transport VLAN</small></div></div><label>Mode<select id="edit-mode"><option value="access">Access</option><option value="trunk">Trunk</option></select></label>${field('edit-vlans','VLAN autorisés',l.vlans.join(','))}<label class="check"><input type="checkbox" id="edit-enabled" ${l.enabled?'checked':''}>Liaison active</label><button class="button primary full" id="edit-save">Appliquer au simulateur</button><button class="text-button danger" id="edit-delete">Supprimer la liaison</button>`;
    $('edit-mode').value=l.mode;$('edit-save').onclick=()=>safe(()=>{const candidate=structuredClone(graph),x=candidate.links.find(x=>x.id===l.id);x.mode=$('edit-mode').value;x.vlans=C.vlanList($('edit-vlans').value);x.enabled=$('edit-enabled').checked;C.validateGraph(candidate);graph=candidate;changed();});
    $('edit-delete').onclick=()=>{graph.links=graph.links.filter(x=>x.id!==l.id);changed();};return;
  }
  const n=graph.nodes.find(n=>n.id===selected.id);if(!n){box.innerHTML='<p class="field-help">Ajoutez un équipement pour commencer.</p>';return;}
  box.innerHTML=`<div class="selected-node"><span class="stat-icon violet">${icons[n.kind]}</span><div><strong>${esc(n.name)}</strong><small>${labels[n.kind]}</small></div></div>${field('edit-name','Nom',n.name)}${field('edit-ip','IPv4 / préfixe',n.address)}<div class="field-row">${field('edit-vlan','VLAN',n.vlan)}${field('edit-gw','Passerelle',n.gateway||'')}</div><label class="check"><input id="edit-enabled" type="checkbox" ${n.enabled?'checked':''}>Équipement actif</label>${n.kind==='router'?`<label class="check"><input id="edit-routing" type="checkbox" ${n.routing?'checked':''}>Routage inter-VLAN</label><label>Interfaces (une par ligne : VLAN IP/préfixe)<textarea id="edit-gws" rows="4" spellcheck="false">${esc(Object.entries(n.gateways).map(([v,a])=>v+' '+a).join('\n'))}</textarea></label><p class="field-help">Chaque ligne est une sous-interface (router-on-a-stick). Les postes du VLAN utilisent cette IP comme passerelle.</p>`:''}<button class="button primary full" id="edit-save">Appliquer au simulateur</button><div class="divider"></div><label>Relier à<select id="link-target"><option value="">Choisir un équipement</option>${graph.nodes.filter(x=>x.id!==n.id).map(x=>`<option value="${esc(x.id)}">${esc(x.name)}</option>`).join('')}</select></label><button class="button secondary full" id="add-link">+ Créer une liaison access</button><p class="field-help">Le nouveau lien utilise le VLAN de cet équipement. Cliquez sur le lien pour le passer en trunk.</p><button class="text-button danger" id="edit-delete">Supprimer l’équipement</button>`;
  if(n.kind==='router'){$('edit-ip').readOnly=true;$('edit-vlan').readOnly=true;$('edit-gw').disabled=true;}
  $('edit-save').onclick=()=>safe(()=>{const candidate=structuredClone(graph),x=candidate.nodes.find(x=>x.id===n.id);x.name=$('edit-name').value.trim();x.address=$('edit-ip').value.trim();x.vlan=C.vlan($('edit-vlan').value);x.gateway=$('edit-gw').value.trim();x.enabled=$('edit-enabled').checked;if(x.kind==='router'){x.routing=$('edit-routing').checked;const gws={};for(const line of $('edit-gws').value.split('\n').map(s=>s.trim()).filter(Boolean)){const [v,a,extra]=line.split(/\s+/);if(!a||extra)throw Error('Interface : « VLAN IP/préfixe » attendu, ex. 10 192.168.10.1/24.');const id=C.vlan(v);if(gws[id])throw Error('VLAN '+id+' déclaré deux fois.');C.cidr(a);gws[id]=a;}const keys=Object.keys(gws);if(!keys.length)throw Error('Au moins une interface.');x.gateways=gws;x.vlan=+keys[0];x.address=gws[keys[0]];x.gateway='';}C.validateGraph(candidate);graph=candidate;changed();});
  $('add-link').onclick=()=>safe(()=>{const target=$('link-target').value;if(!target)throw Error('Choisir un équipement cible.');if(graph.links.length>=80)throw Error('80 liens maximum.');if(graph.links.some(l=>(l.a===n.id&&l.b===target)||(l.b===n.id&&l.a===target)))throw Error('Ces équipements sont déjà reliés.');graph.links.push({id:'l'+Date.now(),a:n.id,b:target,mode:'access',vlans:[n.vlan],enabled:true});changed();});
  $('edit-delete').onclick=()=>{if(!confirm('Supprimer cet équipement et ses liaisons ?'))return;graph.nodes=graph.nodes.filter(x=>x.id!==n.id);graph.links=graph.links.filter(l=>l.a!==n.id&&l.b!==n.id);selected={type:'node',id:graph.nodes[0]?.id};changed();};
}
function changed(){highlight=[];save();renderGraph();renderInspector();$('ping-result').className='result neutral';$('ping-result').textContent='Topologie modifiée : relancez le test de connectivité.';}
function addNode(kind){safe(()=>{if(graph.nodes.length>=30)throw Error('30 équipements maximum.');const i=graph.nodes.length,used=new Set(graph.nodes.map(n=>n.address.split('/')[0]));let h=40;while(used.has('192.168.10.'+h)&&h<250)h++;
  const n={id:'n'+Date.now(),name:`${({pc:'PC',server:'SRV',switch:'SW',router:'R'})[kind]}-${i+1}`,kind,address:`192.168.10.${h}/24`,gateway:'192.168.10.1',vlan:10,enabled:true,x:100+(i%5)*190,y:80+Math.floor(i/5)%3*150};
  if(kind==='router')Object.assign(n,{address:'192.168.10.1/24',gateway:'',routing:true,gateways:{10:'192.168.10.1/24',20:'192.168.20.1/24'}});
  graph.nodes.push(n);selected={type:'node',id:n.id};changed();});}
$('add-pc').onclick=()=>addNode('pc');$('add-server').onclick=()=>addNode('server');$('add-switch').onclick=()=>addNode('switch');$('add-router').onclick=()=>addNode('router');
// Glisser-déposer des équipements (coordonnées converties dans le repère du SVG)
let drag=null;
$('topology').addEventListener('pointerdown',e=>{const g=e.target.closest('[data-node]');const n=g&&graph.nodes.find(n=>n.id===g.dataset.node);if(n)drag={n,sx:e.clientX,sy:e.clientY,moved:false};});
window.addEventListener('pointermove',e=>{if(!drag)return;if(!drag.moved&&Math.hypot(e.clientX-drag.sx,e.clientY-drag.sy)<5)return;drag.moved=true;const svg=$('topology'),pt=svg.createSVGPoint();pt.x=e.clientX;pt.y=e.clientY;const p=pt.matrixTransform(svg.getScreenCTM().inverse());drag.n.x=Math.round(Math.min(960,Math.max(40,p.x)));drag.n.y=Math.round(Math.min(450,Math.max(50,p.y)));renderGraph();});
window.addEventListener('pointerup',()=>{if(drag?.moved){selected={type:'node',id:drag.n.id};save();renderGraph();renderInspector();}drag=null;});
$('reset-lab').onclick=()=>{if(confirm('Remplacer votre topologie par le lab initial ?')){graph=C.initial();selected={type:'node',id:'sw1'};changed();}};
$('ping-btn').onclick=()=>safe(()=>{const r=C.ping(graph,$('ping-source').value,$('ping-target').value);highlight=r.path;renderGraph();$('ping-result').className='result '+(r.ok?'success':'error');$('ping-result').textContent=(r.ok?'✓ Trajet possible — ':'× Trajet impossible — ')+r.reason+(r.path.length?' Chemin : '+r.path.map(id=>graph.nodes.find(n=>n.id===id).name).join(' → '):'');});
$('export-project').onclick=()=>download('netlab-projet.json',JSON.stringify({version:1,...graph},null,2),'application/json');
$('import-project').onclick=()=>$('project-file').click();$('project-file').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{if(f.size>200000)throw Error('Fichier trop volumineux (200 Ko maximum).');const g=C.validateGraph(JSON.parse(await f.text()));if(!confirm('Remplacer le lab courant par ce fichier ?'))return;graph=g;selected={type:'node',id:g.nodes[0]?.id};changed();toast('Lab importé.');}catch(e){toast(e.message);}finally{$('project-file').value='';}};

const TL=NetTemplates;let tplCat='switch';
$('template-cats').innerHTML=Object.entries(TL.cats).map(([k,[name,sub,icon]])=>`<button data-cat="${k}" class="template"><span>${icon}</span><b>${esc(name)}</b><small>${esc(sub)} · ${TL.templates.filter(t=>t.cat===k).length} modèles</small></button>`).join('');
document.querySelectorAll('[data-cat]').forEach(b=>b.onclick=()=>{tplCat=b.dataset.cat;template=null;renderTemplate();});
function paramHtml(f){const id='param-'+f.id,help=f.help?`<p class="field-help">${esc(f.help)}</p>`:'';
  if(f.type==='check')return `<label class="check"><input type="checkbox" id="${id}" ${f.value?'checked':''}>${esc(f.label)}</label>`;
  if(f.type==='select')return `<label>${esc(f.label)}<select id="${id}">${f.options.map(([v,l])=>`<option value="${esc(v)}"${v===f.value?' selected':''}>${esc(l)}</option>`).join('')}</select></label>${help}`;
  if(f.type==='area')return `<label>${esc(f.label)}<textarea id="${id}" rows="${Math.min(8,String(f.value).split('\n').length+1)}" spellcheck="false" autocomplete="off">${esc(f.value)}</textarea></label>${help}`;
  return field(id,f.label,f.value)+help;}
function currentTemplate(){const list=TL.templates.filter(t=>t.cat===tplCat);return list.find(t=>t.id===template)||list[0];}
function renderTemplate(){const t=currentTemplate(),list=TL.templates.filter(x=>x.cat===tplCat);template=t.id;
  document.querySelectorAll('[data-cat]').forEach(b=>b.classList.toggle('active',b.dataset.cat===tplCat));
  $('script-form').innerHTML=`<label>Modèle<select id="tpl-select">${list.map(x=>`<option value="${esc(x.id)}"${x.id===t.id?' selected':''}>${esc(x.label)}</option>`).join('')}</select></label><div class="divider"></div>`+t.fields.map(paramHtml).join('')+'<button class="button primary full" type="submit">⌘ Générer le script</button><p class="field-help">Le script se met à jour pendant la saisie. Les valeurs sont validées (aucun caractère spécial accepté) et ne sont pas enregistrées.</p>';
  $('tpl-select').onchange=e=>{template=e.target.value;renderTemplate();};
  $('script-form').onsubmit=e=>{e.preventDefault();generate(true);};
  $('script-form').oninput=e=>{if(e.target.id==='tpl-select')return;clearTimeout(generate.timer);generate.timer=setTimeout(()=>generate(false),250);};
  generate(false);}
function generate(loud){const t=currentTemplate();try{const p={};for(const f of t.fields){const el=$('param-'+f.id);p[f.id]=f.type==='check'?el.checked:el.value;}generated=t.gen(p);$('code-title').textContent=generated.title;$('code-filename').textContent=generated.filename;$('code-output').textContent=generated.code;$('script-notes').textContent=generated.notes;$('copy-script').disabled=false;$('download-script').disabled=false;if(loud)toast('Script généré.');}catch(e){generated=null;$('code-title').textContent='Paramètres à corriger';$('code-output').textContent='⚠ '+e.message;$('script-notes').textContent='Aucun script généré tant que les paramètres sont invalides.';$('copy-script').disabled=true;$('download-script').disabled=true;if(loud)toast(e.message);}}
$('copy-script').onclick=async()=>{if(!generated)return;try{await navigator.clipboard.writeText(generated.code);toast('Script copié.');}catch{toast('Copie indisponible : sélectionnez le texte ou téléchargez le fichier.');}};
// BOM UTF-8 pour les .ps1 : sinon Windows PowerShell 5.1 les lit en ANSI et casse les accents.
$('download-script').onclick=()=>{if(generated)download(generated.filename,(generated.filename.endsWith('.ps1')?'﻿':'')+generated.code);};

const labs=[{title:'Un VLAN, deux postes',desc:'Un poste ne rejoint plus le serveur AD. Retrouvez la cohérence entre adressage et VLAN.',time:'15 min',steps:['Chargez le scénario : le serveur AD est placé dans le mauvais VLAN.','Dans Topologie, testez PC-ÉTUDIANT → SRV-AD et lisez le diagnostic.','Corrigez le VLAN du serveur, puis testez et validez ici.'],setup:g=>{g.nodes.find(n=>n.id==='ad1').vlan=20;},check:g=>C.ping(g,'pc1','ad1').ok},
{title:'La liaison silencieuse',desc:'L’adressage est correct, mais le trafic ne passe pas. Remontez le chemin physique du lab.',time:'10 min',steps:['Chargez le scénario : une liaison est coupée.','Testez PC-ÉTUDIANT → SRV-AD, puis inspectez les liens.','Réactivez la liaison défaillante. Relancez le test avant de valider.'],setup:g=>{g.links[0].enabled=false;},check:g=>C.ping(g,'pc1','ad1').ok},
{title:'D’un réseau à l’autre',desc:'Faites communiquer le poste étudiant avec le serveur Linux, sans fusionner les VLAN.',time:'20 min',steps:['Chargez le scénario et testez PC-ÉTUDIANT → SRV-LINUX.','Vérifiez les deux passerelles et les interfaces fixes du routeur.','Activez le routage inter-VLAN sur R-INTERVLAN, puis validez. Gardez les VLAN 10 et 20 distincts.'],setup:g=>{},check:g=>{const a=g.nodes.find(n=>n.id==='pc1'),b=g.nodes.find(n=>n.id==='lin1');return a?.vlan===10&&b?.vlan===20&&C.ping(g,'pc1','lin1').ok;}}];
let progress={};try{progress=JSON.parse(localStorage.getItem('netlab-progress')||'{}')||{};}catch{}
function renderLabs(){$('lab-cards').innerHTML=labs.map((l,i)=>`<article class="panel lab-card"><span class="lab-num">0${i+1}</span><span class="tag purple" style="float:right">${progress[i]?'VALIDÉ':'À EXPLORER'}</span><h3>${l.title}</h3><p>${l.desc}</p><div class="lab-meta">${l.time} · ${i<2?'Diagnostic L2':'Routage L3'}</div><button class="button secondary full" data-lab="${i}">Ouvrir le TP →</button></article>`).join('');document.querySelectorAll('[data-lab]').forEach(b=>b.onclick=()=>openLab(+b.dataset.lab));}
function openLab(i){lab=i;const l=labs[i];$('lab-work').hidden=false;$('lab-work').innerHTML=`<span class="eyebrow">TP 0${i+1} · MISSION</span><h2>${l.title}</h2><ol>${l.steps.map(s=>`<li>${s}</li>`).join('')}</ol><button id="lab-load" class="button primary">Charger le scénario</button><button id="lab-go" class="button secondary">Ouvrir la topologie</button><button id="lab-check" class="button secondary">Vérifier ma solution</button><div id="lab-result" class="result neutral" style="margin-top:16px">Le chargement remplace la topologie actuelle. Exportez-la si nécessaire.</div>`;
  $('lab-load').onclick=()=>{if(!confirm('Charger ce TP et remplacer la topologie actuelle ?'))return;graph=C.initial();l.setup(graph);selected={type:'node',id:'sw1'};changed();navigate('topologie');toast('Scénario chargé. Revenez dans Travaux pratiques pour valider.');};$('lab-go').onclick=()=>navigate('topologie');$('lab-check').onclick=()=>{let ok=false;try{ok=l.check(graph);}catch{}$('lab-result').className='result '+(ok?'success':'error');$('lab-result').textContent=ok?'✓ Objectif de connectivité atteint. Expliquez à votre enseignant la cause et la correction.':'Le test ne passe pas encore. Reprenez le diagnostic et vérifiez les équipements attendus.';if(ok){progress[i]=true;try{localStorage.setItem('netlab-progress',JSON.stringify(progress));}catch{}renderLabs();}};
}

const token=document.querySelector('meta[name=netlab-token]').content;
async function api(path,payload){const r=await fetch(path,{method:payload?'POST':'GET',headers:{'X-NetLab-Token':token,...(payload?{'Content-Type':'application/json'}:{})},...(payload?{body:JSON.stringify(payload)}:{})});const d=await r.json();if(!r.ok)throw Error(d.error||'Erreur du serveur local.');return d;}
const ipOf=v=>[24,16,8,0].map(s=>Math.floor(v/2**s)%256).join('.');
// Réseaux de l'inventaire (plusieurs VLAN possibles) et réseau d'appartenance de chaque hôte.
function scanNets(){if(scan?.networks?.length)return scan.networks;return String(scan?.network||'').split(/[\s,;]+/).filter(s=>s.includes('/'));}
function inNet(ip,n){const [b,p]=n.split('/'),size=2**(32-p),v=C.ip(ip);return Math.floor(v/size)*size===C.ip(b);}
function netOf(h){if(h.network)return h.network;return scanNets().find(n=>inNet(h.ip,n))||scanNets()[0]||'?';}
function renderScan(){if(!scan)return;const running=['running','cancelling'].includes(scan.status),demo=scan.source==='demo',disc=scan.mode==='discover';
  $('scan-start').disabled=running;$('disc-start').disabled=running;$('scan-cancel').disabled=!running||scan.status==='cancelling';$('scan-demo').disabled=running;
  $('scan-status').textContent=({running:disc?'Recherche des sous-réseaux…':'Inventaire en cours…',cancelling:'Arrêt en cours…',completed:demo?'Un exemple pour explorer.':disc?'Découverte terminée.':'Inventaire terminé.',cancelled:'Arrêté.',error:'Interrompu.',idle:'Prêt à explorer.'})[scan.status]||scan.status;
  $('scan-summary').textContent=(demo?'Données fictives — aucun scan réalisé. ':disc?scan.network+' · ping des passerelles probables (.1 et .254) de chaque /24. ':scan.network?scan.network+' · ICMP + 6 ports TCP. ':'')+(scan.error||'');
  $('scan-progress').max=scan.total||1;$('scan-progress').value=scan.done||0;
  $('scan-found').textContent=disc?(scan.subnets||[]).length:scan.hosts.length;$('scan-found-label').textContent=disc?'sous-réseaux trouvés':'hôtes répondants';
  $('scan-tested').textContent=`${scan.done} / ${scan.total}`;$('scan-source-tag').textContent=demo?'DÉMONSTRATION':scan.status==='idle'?'AUCUN SCAN':'OBSERVATIONS RÉELLES';
  renderSubnets();
  if(disc)return;
  $('scan-empty').hidden=scan.hosts.length>0;
  // Carte : un segment par réseau (VLAN), reliés par un routeur déduit quand il y en a plusieurs.
  const nets=scanNets(),groups=nets.map(n=>({net:n,hosts:scan.hosts.filter(h=>netOf(h)===n)})).filter(g=>g.hosts.length),multi=groups.length>1,PER=32;
  let out='',y=20;
  if(multi){out+=`<rect x="380" y="${y}" width="240" height="46" rx="10" fill="#fff3e8" stroke="#f0c9a0"/><text x="500" y="${y+20}" text-anchor="middle" font-size="11" fill="#b5651d">⇄ ROUTAGE INTER-VLAN</text><text x="500" y="${y+36}" text-anchor="middle" font-size="9.5" fill="#c08a5a">déduit : réseaux joignables depuis ce PC</text>`;y+=86;}
  const backboneTop=y-40;let lastPill=0;
  groups.forEach((g,gi)=>{const shown=g.hosts.slice(0,PER),rows=Math.ceil(shown.length/8);
    out+=`<rect x="370" y="${y}" width="260" height="46" rx="10" fill="#f0ecff" stroke="#dacef6"/><text x="500" y="${y+19}" text-anchor="middle" font-size="11" fill="#7562ae">${multi?'VLAN / RÉSEAU '+(gi+1):'SEGMENT LOGIQUE'}</text><text x="500" y="${y+35}" text-anchor="middle" font-size="11" fill="#9184b2">${esc(g.net)} · ${g.hosts.length} hôte(s)</text>`;
    lastPill=y;const top=y+46;
    shown.forEach((h,i)=>{const col=i%8,row=Math.floor(i/8),x=70+col*122,hy=top+70+row*100,[label,color,icon]=hostRole(h),nm=shortName(h);
      out+=`<g><title>${esc(h.ip)}${h.name?' · '+esc(h.name):''} — ${esc(label)}${h.vendor?' · '+esc(h.vendor):''}</title><line x1="500" y1="${top}" x2="${x}" y2="${hy-24}" stroke="#d3cce7" stroke-dasharray="4 5"/><rect x="${x-24}" y="${hy-24}" width="48" height="48" rx="12" fill="white" stroke="${color}" stroke-opacity=".55"/><text x="${x}" y="${hy+8}" text-anchor="middle" font-size="25" fill="${color}">${icon}</text>${h.icmp?'':`<circle cx="${x+20}" cy="${hy-20}" r="5" fill="#e3b45a"><title>Pas de réponse ICMP</title></circle>`}<text x="${x}" y="${hy+40}" text-anchor="middle" font-size="10" fill="#71788f">${esc(h.ip)}</text>${nm?`<text x="${x}" y="${hy+53}" text-anchor="middle" font-size="9" fill="#a0a4b3">${esc(nm)}</text>`:''}</g>`;});
    if(g.hosts.length>PER)out+=`<text x="500" y="${top+70+rows*100-28}" text-anchor="middle" font-size="10" fill="#9691a7">+ ${g.hosts.length-PER} autre(s) dans le tableau</text>`;
    y=top+70+rows*100+(g.hosts.length>PER?20:0);});
  if(multi)out=`<line x1="500" y1="${backboneTop}" x2="500" y2="${lastPill}" stroke="#f0c9a0" stroke-width="3" stroke-dasharray="7 5"/>`+out;
  const svg=$('scan-map');svg.setAttribute('viewBox',`0 0 1000 ${Math.max(380,y)}`);svg.innerHTML=out;
  $('scan-hosts').innerHTML=scan.hosts.map(h=>{const [label,color]=hostRole(h);return `<tr><td>${esc(h.ip)}</td><td><small>${esc(netOf(h))}</small></td><td>${esc(h.name||'—')}</td><td><span class="mono">${esc(h.mac||'—')}</span>${h.vendor?'<br><small>'+esc(h.vendor)+'</small>':''}</td><td>${h.icmp?'ICMP':h.source==='arp'?'Cache ARP seulement':'TCP seulement'}</td><td>${h.ports.length?h.ports.map(p=>`<span class="service">${p}</span>`).join(''):'Aucun parmi les 6 testés'}</td><td><span class="role" style="color:${color}">${esc(label)}</span></td></tr>`;}).join('');
}
// Résultats de la découverte : cases à cocher pour choisir les réseaux à inventorier.
let lastSubnets=[];
function renderSubnets(){if(scan.mode==='discover')lastSubnets=scan.subnets||[];const box=$('disc-results');
  if(!lastSubnets.length){box.innerHTML=scan.mode==='discover'&&scan.status==='completed'?'<p class="field-help">Aucune passerelle n’a répondu. Vérifier la plage, le routage et les pare-feu (le ping peut être bloqué).</p>':'';return;}
  box.innerHTML=`<p class="field-help">${lastSubnets.length} sous-réseau(x) joignable(s) :</p>`+lastSubnets.map((s,i)=>`<label class="check"><input type="checkbox" data-subnet="${esc(s.network)}" ${i<8?'checked':''}>${esc(s.network)} <small class="muted">passerelle ${esc(s.gateways.join(' / '))}</small></label>`).join('')+'<button class="button secondary full" id="disc-use" type="button">↑ Inventorier les réseaux cochés (8 max)</button>';
  $('disc-use').onclick=()=>{const sel=[...document.querySelectorAll('[data-subnet]:checked')].map(c=>c.dataset.subnet);if(!sel.length)return toast('Cocher au moins un réseau.');if(sel.length>8)return toast('8 réseaux maximum par inventaire.');$('scan-network').value=sel.join(', ');$('scan-network').focus();toast('Réseaux ajoutés : cliquer sur « Lancer l’inventaire ».');};}
// Indice de rôle déduit des ports ouverts : jamais une certitude (affiché avec « ? »).
function hostRole(h){const p=new Set(h.ports||[]);
  if(p.has(53)&&p.has(445))return ['Contrôleur de domaine ?','#be4b8c','▦','server'];
  if(p.has(445)||p.has(3389))return ['Windows ?','#3d74c9','▣','pc'];
  if(p.has(22)&&(p.has(80)||p.has(443)||p.has(53)))return ['Serveur Linux ?','#7055df','▥','server'];
  if(p.has(22))return ['SSH : Linux, switch… ?','#29988b','⌘','server'];
  if(p.has(80)||p.has(443))return ['Interface web : box, imprimante… ?','#c9771f','⇄','server'];
  return ['Indéterminé','#9aa0b4','▣','pc'];}
function shortName(h){const n=String(h.name||'').split('.')[0];return n.length>16?n.slice(0,15)+'…':n;}
async function poll(){try{scan=await api('/api/status');renderScan();if(['running','cancelling'].includes(scan.status))polling=setTimeout(poll,900);}catch(e){toast(e.message);polling=setTimeout(poll,3000);}}
function needConsent(){if(!$('scan-consent').checked)throw Error('Confirmez votre autorisation sur ce réseau.');}
$('scan-start').onclick=async()=>{try{needConsent();scan=await api('/api/scan',{networks:$('scan-network').value.trim(),consent:true});renderScan();clearTimeout(polling);poll();}catch(e){toast(e.message);}};
$('disc-start').onclick=async()=>{try{needConsent();scan=await api('/api/discover',{range:$('disc-range').value.trim(),consent:true});renderScan();clearTimeout(polling);poll();}catch(e){toast(e.message);}};
$('scan-cancel').onclick=async()=>{try{scan=await api('/api/cancel',{});renderScan();}catch(e){toast(e.message);}};
$('scan-demo').onclick=()=>{clearTimeout(polling);const n10='192.168.10.0/24',n20='192.168.20.0/24',n99='192.168.99.0/24';
  scan={source:'demo',mode:'scan',status:'completed',networks:[n10,n20,n99],network:[n10,n20,n99].join(', '),done:762,total:762,hosts:[
  {ip:'192.168.10.1',network:n10,name:'routeur.sio.test',mac:'00:1E:13:4A:10:01',vendor:'Cisco',icmp:true,ports:[80,443],source:'demo'},
  {ip:'192.168.10.10',network:n10,name:'pc-etudiant01.sio.test',mac:'08:00:27:3C:11:0A',vendor:'VirtualBox',icmp:true,ports:[3389],source:'demo'},
  {ip:'192.168.10.11',network:n10,name:'pc-etudiant02.sio.test',mac:'08:00:27:3C:11:0B',vendor:'VirtualBox',icmp:true,ports:[3389],source:'demo'},
  {ip:'192.168.10.55',network:n10,name:'',mac:'3C:52:82:77:55:37',vendor:'HP',icmp:false,ports:[],source:'arp'},
  {ip:'192.168.20.1',network:n20,name:'',mac:'',vendor:'',icmp:true,ports:[],source:'demo'},
  {ip:'192.168.20.10',network:n20,name:'srv-ad.sio.test',mac:'',vendor:'',icmp:true,ports:[53,445,3389],source:'demo'},
  {ip:'192.168.20.30',network:n20,name:'srv-web.sio.test',mac:'',vendor:'',icmp:false,ports:[22,80],source:'demo'},
  {ip:'192.168.99.1',network:n99,name:'',mac:'',vendor:'',icmp:true,ports:[],source:'demo'},
  {ip:'192.168.99.2',network:n99,name:'sw-sio.sio.test',mac:'',vendor:'',icmp:true,ports:[22],source:'demo'}]};renderScan();};
$('scan-detect').onclick=async()=>{try{const d=await api('/api/local');if(!d.suggestion)throw Error('Aucun réseau privé détecté sur ce PC : saisir la plage à la main.');$('scan-network').value=d.suggestion;if(!$('disc-range').value)$('disc-range').value=d.ip.split('.').slice(0,2).join('.')+'.0.0/16';toast(`Ce PC : ${d.ip}/${d.prefix} (${d.card}). Réseau proposé : ${d.suggestion}.`);}catch(e){toast(e.message);}};
// Inventaire -> simulateur. Un réseau : un switch. Plusieurs : un switch par VLAN + un routeur inter-VLAN.
$('scan-topo').onclick=()=>safe(()=>{if(!scan?.hosts.length)throw Error('Aucun inventaire à envoyer vers la topologie.');
  const nets=scanNets().filter(n=>scan.hosts.some(h=>netOf(h)===n)).slice(0,8),multi=nets.length>1;
  const infos=nets.map((n,i)=>{const [b,p]=n.split('/'),prefix=+p,base=C.ip(b),size=2**(32-prefix),hosts=scan.hosts.filter(h=>netOf(h)===n);
    const used=new Set(hosts.map(h=>C.ip(h.ip))),cands=[base+1,base+size-2];
    const gw=multi?(cands.find(v=>used.has(v))??cands.find(v=>!used.has(v))??base+1):null; // l'hôte en .1/.254 est sans doute le vrai routeur
    let sw=base+size-2;while((used.has(sw)||sw===gw)&&sw>base+1)sw--;
    return {n,prefix,vlan:multi?10*(i+1):1,gw,sw,hosts:hosts.filter(h=>C.ip(h.ip)!==gw)};});
  const budget=30-nets.length-(multi?1:0),alloc=infos.map(()=>0);let left=budget,more=true;
  while(left>0&&more){more=false;infos.forEach((inf,i)=>{if(left>0&&alloc[i]<inf.hosts.length){alloc[i]++;left--;more=true;}});}
  const total=infos.reduce((s,inf)=>s+inf.hosts.length,0),kept=alloc.reduce((a,b)=>a+b,0);
  if(!confirm(`Remplacer la topologie par ${kept} hôte(s)${multi?` répartis dans ${nets.length} VLAN reliés par un routeur`:''}${total>kept?` (${total-kept} non repris : 30 équipements maximum)`:''} ? Exportez d’abord votre lab si besoin.`))return;
  const g={nodes:[],links:[]};let lid=0;const link=(a,b,v)=>g.links.push({id:'l'+(++lid),a,b,mode:'access',vlans:[v],enabled:true});
  if(multi){const gws={};infos.forEach(inf=>gws[inf.vlan]=`${ipOf(inf.gw)}/${inf.prefix}`);
    g.nodes.push({id:'r-scan',name:'R-INTERVLAN',kind:'router',address:gws[infos[0].vlan],gateway:'',vlan:infos[0].vlan,routing:true,gateways:gws,x:500,y:60,enabled:true});}
  infos.forEach((inf,i)=>{const cx=multi?Math.round(Math.min(930,Math.max(70,1000*(i+0.5)/infos.length))):500,swId='sw'+(i+1);
    g.nodes.push({id:swId,name:multi?`SW-VLAN${inf.vlan}`:'SW-INVENTAIRE',kind:'switch',address:`${ipOf(inf.sw)}/${inf.prefix}`,vlan:inf.vlan,x:cx,y:multi?180:250,enabled:true});
    if(multi)link(swId,'r-scan',inf.vlan);
    const hs=inf.hosts.slice(0,alloc[i]);
    hs.forEach((h,j)=>{let x,y;if(multi){const cols=infos.length>4?1:2,rows=Math.ceil(hs.length/cols),step=rows>1?Math.min(85,170/(rows-1)):0;x=cols===2?cx+(j%2?48:-48):cx;y=280+Math.floor(j/cols)*step;}
      else{const a=2*Math.PI*j/hs.length-Math.PI/2;x=500+400*Math.cos(a);y=250+175*Math.sin(a);}
      const id=`h${i+1}-${j+1}`,nm=(String(h.name||'').split('.')[0]||'H-'+h.ip.split('.').pop()).slice(0,40);
      g.nodes.push({id,name:nm,kind:hostRole(h)[3],address:`${h.ip}/${inf.prefix}`,gateway:multi?ipOf(inf.gw):'',vlan:inf.vlan,x:Math.round(Math.min(960,Math.max(40,x))),y:Math.round(Math.min(450,Math.max(50,y))),enabled:true});
      link(id,swId,inf.vlan);});});
  graph=C.validateGraph(g);selected={type:'node',id:multi?'r-scan':'sw1'};changed();navigate('topologie');
  toast(multi?'VLAN recréés : un switch par réseau, routeur inter-VLAN avec les passerelles. Testez un ping entre VLAN !':'Inventaire recréé dans la topologie (liens logiques, pas le câblage réel).');});
$('scan-json').onclick=()=>{if(!scan?.hosts.length)return toast('Aucun inventaire à exporter.');download('netlab-inventaire.json',JSON.stringify({...scan,mapType:'logical-subnet-membership-not-physical',exportedAt:new Date().toISOString()},null,2),'application/json');};
$('scan-csv').onclick=()=>{if(!scan?.hosts.length)return toast('Aucun inventaire à exporter.');const cell=v=>{let s=String(v??'').replace(/[;\r\n"]/g,' ');if(/^[=+\-@]/.test(s))s="'"+s;return s;};download('netlab-inventaire.csv','\ufeffIP;Reseau;Nom;MAC;Constructeur;ICMP;Ports TCP;Role probable;Origine\r\n'+scan.hosts.map(h=>[h.ip,netOf(h),h.name,h.mac,h.vendor,h.icmp?'oui':'non',h.ports.join(','),hostRole(h)[0],scan.source==='demo'?'demo':(h.source||'scan')].map(cell).join(';')).join('\r\n'),'text/csv');};
const initialPage=location.hash.slice(1)||'topologie';renderGraph();renderInspector();renderTemplate();renderLabs();navigate(initialPage==='assistant'?'topologie':initialPage);
// Mode réseau : afficher l'adresse à donner aux élèves (la carte physique, jamais la carte VirtualBox).
api('/api/local').then(d=>{if(!d.share_url)return;const p=$('mode-pill');p.innerHTML='<i></i> RÉSEAU · '+esc(d.share_url.replace(/^http:\/\//,'').replace(/\/$/,''));p.title='Adresse à donner aux élèves : '+d.share_url+' (carte : '+d.card+')';}).catch(()=>{});
api('/api/status').then(s=>{scan=s;if(s.status!=='idle'){renderScan();if(['running','cancelling'].includes(s.status))poll();}}).catch(e=>toast(e.message));
const assistantLoader=document.createElement('script');assistantLoader.src='/assistant.js';assistantLoader.dataset.initialPage=initialPage;document.body.appendChild(assistantLoader);
