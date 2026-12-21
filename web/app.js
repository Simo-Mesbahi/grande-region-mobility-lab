import {plan} from './router.js';

const $ = (id) => document.getElementById(id);
const locale = new Intl.NumberFormat('fr-LU');
const n = v => v == null ? '—' : locale.format(v);
const fixed = (v, d = 3) => v == null ? '—' : v.toLocaleString('fr-LU', {minimumFractionDigits:d, maximumFractionDigits:d});
const pct = v => v == null ? '—' : fixed(v * 100, 1) + ' %';
const title = s => String(s || '—').replace(/(^|[ -])\p{L}/gu, value => value.toLocaleUpperCase('fr-LU'));
const localDate = v => new Date(v + 'T12:00:00').toLocaleDateString('fr-LU', {day:'numeric', month:'long', year:'numeric'});
const remote = 'https://raw.githubusercontent.com/Simo-Mesbahi/grande-region-mobility-lab/published-data/';
const germanRemote = remote.replace('published-data/', 'germany-data/');
const palette = ['#496285', '#a35423', '#078575', '#235be1'];
const local = './data/';
let network, model, german, geography, graph, networkBase = local;
const selectedReport = () => $('archive').value === 'allemagne' ? german : model;
const stationLabel = (report, key) => report.station_labels?.[key] ?? title(key);

function elm(type, text, cls) {
  const e = document.createElement(type);
  if (text != null) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

function row(values) {
  const tr = elm('tr');
  for (const value of values) {
    const td = elm('td');
    td.append(value instanceof Node ? value : String(value ?? '—'));
    tr.append(td);
  }
  return tr;
}

function link(name, url) {
  const a = elm('a', name);
  if (/^https:\/\//.test(url)) {
    a.href = url;
    a.rel = 'noopener noreferrer';
  }
  return a;
}

function metricbox(target, values) {
  $(target).replaceChildren(...values.map(([label, value]) => {
    const a = elm('div',null,'metric');
    a.append(elm('p',label),elm('strong',value));
    return a;
  }));
}

async function json(url) {
  const response = await fetch(url, {cache:'no-cache', signal:AbortSignal.timeout(12000)});
  if (!response.ok) throw Error('HTTP ' + response.status);
  return response.json();
}

async function optional(base, file) {
  try {
    return await json(base + file);
  } catch {
    return null;
  }
}

function showTab() {
  const name = location.hash.slice(1);
  const active = ['reseau','analyses','modeles','simulation'].includes(name) ? name : 'reseau';
  $('archive-controls').hidden = active === 'reseau' || !german;
  for (const e of document.querySelectorAll('[data-tab]')) {
    if (e.dataset.tab === active) e.setAttribute('aria-current','page');
    else e.removeAttribute('aria-current');
    $(e.dataset.tab).hidden = e.dataset.tab !== active;
  }
  requestAnimationFrame(drawCharts);
}

function surface(id) {
  const canvas = $(id);
  if (!canvas || canvas.offsetWidth === 0) return null;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const scale = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = width * scale;
  canvas.height = height * scale;
  const ctx = canvas.getContext('2d');
  ctx.scale(scale,scale);
  return {ctx,width,height};
}

function drawMap() {
  const scene = surface('map');
  if (!scene || !geography?.features?.length || !network) return;
  const {ctx,width,height} = scene;
  const pick = $('country').value;
  const countries = new Map(network.communes.map(c => [c.id,c]));
  const polygons = geography.features.flatMap(f => {
    if (pick && f.properties.country !== pick) return [];
    const sequences = f.geometry.type === 'Polygon' ? [f.geometry.coordinates] :
      f.geometry.type === 'MultiPolygon' ? f.geometry.coordinates : [];
    return sequences.map(points => ({points, record:f.properties}));
  });
  if (!polygons.length) return;
  let xmin=Infinity, ymin=Infinity, xmax=-Infinity, ymax=-Infinity;
  for (const {points} of polygons) for (const ring of points) for (const [x,y] of ring) {
    xmin=Math.min(xmin,x); xmax=Math.max(xmax,x); ymin=Math.min(ymin,y); ymax=Math.max(ymax,y);
  }
  const scale=Math.min((width-24)/(xmax-xmin), (height-24)/((ymax-ymin)*1.48));
  const project = (x,y) => [width/2+(x-(xmin+xmax)/2)*scale, height/2-(y-(ymin+ymax)/2)*scale*1.48];
  ctx.fillStyle='#172e4a';
  ctx.fillRect(0,0,width,height);
  for (const {points,record} of polygons) {
    const service=countries.get(record.id)?.service;
    ctx.beginPath();
    for (const ring of points) {
      ring.forEach(([lon,lat],i) => {
        const [x,y]=project(lon,lat);
        if (i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
      });
      ctx.closePath();
    }
    ctx.fillStyle=service ? record.country==='LU' ? '#6aa9ee' : '#2c6097' : '#596c83';
    ctx.fill('evenodd');
    ctx.strokeStyle='#112843';
    ctx.lineWidth=.55;
    ctx.stroke();
  }
  ctx.font='600 11px system-ui';
  for (const place of network.communes) {
    if (pick && place.country !== pick) continue;
    if (!['Luxembourg','Metz','Arlon','Trier','Esch-sur-Alzette','Perl'].includes(place.name)) continue;
    const [x,y]=project(place.lon,place.lat);
    ctx.fillStyle='#f6d79c'; ctx.beginPath(); ctx.arc(x,y,2.4,0,Math.PI*2); ctx.fill();
    ctx.fillStyle='#f2f7ff'; ctx.fillText(place.name,x+5,y-2);
  }
}

function lineChart(id, series, limit, options={}) {
  const scene = surface(id);
  if (!scene) return;
  const {ctx,width,height} = scene;
  const w = width-60, h = height-45;
  ctx.font='11px system-ui';
  ctx.textAlign='right';
  const x = t => 43 + t*w;
  const y = t => 10 + (1-t/limit)*h;
  for (let j=0;j<=4;j++) {
    const value = j*limit/4;
    ctx.strokeStyle='#e3ebf5';ctx.beginPath();ctx.moveTo(x(0),y(value));ctx.lineTo(x(1),y(value));ctx.stroke();
    ctx.fillStyle='#526783'; ctx.fillText(options.fraction ? pct(value) : n(Math.round(value)),x(0)-5,y(value)+4);
  }
  ctx.textAlign='center';
  (options.labels || []).forEach(([t,label]) => ctx.fillText(label,x(t),height-10));
  if (options.diagonal) {
    ctx.strokeStyle='#94a6bf';ctx.setLineDash([5,4]);ctx.beginPath();ctx.moveTo(x(0),y(0));ctx.lineTo(x(1),y(1));ctx.stroke();ctx.setLineDash([]);
  }
  series.forEach(({color, points}) => {
    ctx.lineWidth=2;ctx.strokeStyle=color;ctx.fillStyle=color;ctx.beginPath();
    points.forEach(([px,py],i) => i ? ctx.lineTo(x(px),y(py)) : ctx.moveTo(x(px),y(py)));
    ctx.stroke();
    if (options.dots) for (const [px,py] of points) {ctx.beginPath();ctx.arc(x(px),y(py),3,0,Math.PI*2);ctx.fill();}
  });
}

function drawCharts() {
  if (!$('reseau').hidden) drawMap();
  const report=selectedReport();
  if (!report) return;
  if (!$('analyses').hidden) {
    const values=report.eda.daily;
    const max=Math.max(1,...values.map(v=>v.observed || 0));
    const steps=Math.max(1,values.length-1);
    lineChart('daily',[{color:palette[3],points:values.map((v,i)=>[i/steps,v.observed || 0])}],max,{
      labels:[0,.5,1].map(t=>[t,values[Math.round(t*steps)]?.date?.slice(5) || ''])
    });
  }
  if (!$('modeles').hidden) {
    const models=report.benchmark.models;
    const labels=[[0,'0 %'],[.25,'25 %'],[.5,'50 %'],[.75,'75 %'],[1,'100 %']];
    lineChart('pr',models.map((m,i)=>({color:palette[i],points:m.curve})),1,{fraction:true,labels});
    const winner=models.find(m=>m.id===report.benchmark.champion);
    lineChart('calibration',[{color:palette[3],points:winner.calibration.map(p=>[p.predicted,p.observed])}],1,
      {fraction:true,diagonal:true,dots:true,labels});
  }
}

function renderCities() {
  if (!network) return;
  const needle=$('city-search').value.trim().toLocaleLowerCase('fr-LU').normalize('NFD').replace(/\p{Diacritic}/gu,'');
  const country=$('country').value;
  const kinds={national:'Luxembourg',border:'Limitrophe',hub:'Pôle de correspondance'};
  const data=network.communes.filter(c=>(!country || c.country===country)
    && c.name.toLocaleLowerCase('fr-LU').normalize('NFD').replace(/\p{Diacritic}/gu,'').includes(needle));
  data.sort((a,b)=>a.country.localeCompare(b.country) || a.name.localeCompare(b.name,'fr'));
  $('cities').replaceChildren(...data.map(c=>row([c.name,c.country,kinds[c.kind],
    elm('span',c.service?'Recensée':'À vérifier','tag '+(c.service?'good':'warn'))])));
}

function formatTime(seconds) {
  const mins=Math.floor(seconds/60);
  return String(Math.floor(mins/60)%24).padStart(2,'0')+':'+String(mins%60).padStart(2,'0')+(mins>=1440?' (+1 j)':'');
}

async function openGraph() {
  if (graph) return graph;
  const response=await fetch(networkBase+'timetable.json.gz');
  if (!response.ok) throw Error('Graphe horaire indisponible');
  const bytes=new Uint8Array(await response.arrayBuffer());
  const gzip=bytes[0]===31 && bytes[1]===139;
  graph=gzip ? await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).json()
             : JSON.parse(new TextDecoder().decode(bytes));
  if (graph.day!==network.date || graph.revision!==network.revision) {
    graph=null;
    throw Error('Le calendrier et le graphe proviennent de deux mises à jour différentes.');
  }
  return graph;
}

function renderNetwork() {
  if (!network) return;
  metricbox('network-metrics',[
    ['Communes étudiées',n(network.communes.length)],
    ['Communes avec desserte recensée',n(network.communes.filter(c=>c.service).length)],
    ['Arrêts intégrés',n(network.stops)],
    ['Segments horaires',n(network.edges)]
  ]);
  $('schedule-date').textContent=localDate(network.date)+' · Europe/Luxembourg';
  $('snapshot').textContent='Horaires du '+localDate(network.date);
  const status={ready:'Intégré',invalid:'À vérifier',unavailable:'Indisponible',no_service:'Sans service à cette date'};
  $('feeds').replaceChildren(...network.feeds.map(x=>row([link(x.label,x.source),x.country,
    elm('span',status[x.status],'tag '+(x.status==='ready'?'good':'warn')),n(x.edges),n(x.communes)])));
  const options=network.communes.map((c,i)=>({...c,i})).filter(c=>c.service)
    .sort((a,b)=>a.name.localeCompare(b.name,'fr'));
  for (const [id,initial] of [['origin','Arlon'],['destination','Luxembourg']]) {
    $(id).replaceChildren(...options.map(c=>{
      const o=elm('option',c.name+' · '+c.country);
      o.value=c.i;
      o.selected=c.name===initial;
      return o;
    }));
  }
  renderCities();
}

function renderEda() {
  const report=selectedReport();
  if (!report) return;
  const archive=report===german;
  const e=report.eda;
  const description=archive ? 'Arrêts avec révision postérieure' : 'Passages constatés';
  $('titre-analyses').textContent=description;
  $('daily').setAttribute('aria-label',description+' par jour');
  $('analysis-country').hidden=archive;
  $('heat-caption').textContent='';
  metricbox('eda-metrics',[
    ['Correspondances reconstituées',n(e.paired)],
    [archive ? 'Marge insuffisante selon DB' : 'Marge réelle insuffisante',n(e.missed)],
    [archive ? 'Part évaluée du périmètre horaire' : 'Taux observé',
      archive ? pct(report.evidence.eligible_pairs/report.evidence.planned_pairs) : pct(e.missed_rate)],
    ['Retard à l’arrivée P90',fixed(e.inbound_p90,1)+' min']
  ]);
  $('margin').replaceChildren(...e.margin_bands.map(item=>{
    const bar=elm('div',null,'bar');
    const fill=elm('progress',null,'fill');
    fill.max=100;fill.value=item.rate*100;
    fill.setAttribute('aria-label',item.band+' · '+n(item.n)+' observations');
    bar.append(elm('span',item.band),fill,elm('strong',pct(item.rate)));
    return bar;
  }));
  const heat = new Map(e.heatmap.map(cell=>[cell[0]+'/'+cell[1],cell]));
  $('heat').replaceChildren();
  const head=elm('tr');
  head.append(elm('th','Jour'));
  for(let i=5;i<24;i++) head.append(elm('th',String(i)+' h'));
  $('heat').append(head);
  const days=['Lun.','Mar.','Mer.','Jeu.','Ven.','Sam.','Dim.'];
  days.forEach((day,i)=>{
    const line=elm('tr');
    line.append(elm('th',day));
    for(let hour=5;hour<24;hour++){
      const cell=heat.get(i+'/'+hour);
      const data=cell ? pct(cell[3])+' sur '+n(cell[2])+' cas' : 'Aucune observation';
      const b=elm('button',data);
      b.type='button';
      b.dataset.level=cell ? String(Math.min(5,Math.max(1,Math.ceil(cell[3]*24)))) : '0';
      b.title=day+' '+hour+' h · '+data;
      b.setAttribute('aria-label',b.title);
      b.addEventListener('focus',()=>{$('heat-caption').textContent=b.title;});
      b.addEventListener('click',()=>{$('heat-caption').textContent=b.title;});
      const td=elm('td');td.append(b);line.append(td);
    }
    $('heat').append(line);
  });
  renderStations();
}

function renderStations() {
  const report=selectedReport();
  if (!report) return;
  const country=report===german ? 'DE' : $('analysis-country').value;
  $('stations').replaceChildren(...report.eda.stations.filter(x=>!country || x.country===country).map(x=>
    row([stationLabel(report,x.station),x.country,n(x.days),n(x.n),fixed(x.p90_delay,1)+' min',pct(x.rate)])));
}

function renderModels() {
  const report=selectedReport();
  if (!report) return;
  const archive=report===german;
  const b=report.benchmark;
  $('champion').textContent=b.champion_name;
  $('models').replaceChildren(...b.models.map(m=>row([
    m.id===b.champion ? elm('strong',m.name) : m.name,
    fixed(m.selection.brier,4),fixed(m.test.brier,4),fixed(m.test.ap,4),fixed(m.test.roc_auc,4),
    n(m.test.caught)+' / '+n(m.test.missed)+' · '+pct(m.test.recall_at_budget)
  ])));
  const ci=b.delta_brier_ci;
  $('model-note').textContent='Budget d’alertes '+pct(b.alert_budget)+'. '
    +(ci ? 'Gain de Brier face à la référence, intervalle à 95 % par jour ['+fixed(ci[0],4)+' ; '+fixed(ci[1],4)+'].' : '');
  $('model-legend').replaceChildren(...b.models.map((m,i)=>{
    const e=elm('span');
    const dot=elm('i',null,'swatch'); dot.classList.add('model-color-'+i);
    e.append(dot,m.name); return e;
  }));
  const splitLabels={train:'Entraînement',calibration:'Calibration',selection:'Sélection',test:'Test final'};
  $('splits').replaceChildren(...Object.entries(b.splits).map(([name,s])=>
    row([splitLabels[name],s.from,s.to,n(s.days),n(s.n),n(s.missed)])));
  $('cohort-title').textContent=archive ? 'Résultats par gare allemande' : 'Résultats par pays';
  $('cohort-label').textContent=archive ? 'Gare' : 'Pays';
  const groups=b.cohorts.filter(x=>x.dimension===(archive ? 'station' : 'country'));
  const performance=c=>row([archive ? stationLabel(report,c.name) : c.name,n(c.n),n(c.missed),fixed(c.brier,4),fixed(c.reference_brier,4),fixed(c.ap,4)]);
  $('cohorts').replaceChildren(...(archive ? groups.map(performance) : ['LU','BE','FR'].map(code=>{
    const c=groups.find(g=>g.name===code);
    return c ? performance(c) : row([code,'Aucun cas de test','—','—','—','—']);
  })));
}

function renderReport() {
  const report=selectedReport();
  if (!report) return;
  const archive=report===german;
  if (archive) {
    const {eligible_pairs, planned_pairs}=report.evidence;
    $('archive-evidence').textContent=n(eligible_pairs)+' cas sur '+n(planned_pairs)
      +' correspondances planifiées. Les deux horaires ont une révision DB archivée après leur passage prévu.';
  } else {
    $('archive-evidence').textContent='Horaires constatés de Train Nomade et d’Infrabel.';
  }
  renderEda();
  renderModels();
  const stations=[...new Set(report.benchmark.scenarios.map(s=>s.station))];
  const preferred=archive ? 'trier hbf' : 'metz';
  $('sim-station').replaceChildren(...stations.map(s=>{
    const option=elm('option',stationLabel(report,s));
    option.value=s;
    option.selected=s===preferred;
    return option;
  }));
  listCases();
  drawCharts();
}

function listCases() {
  const report=selectedReport();
  if (!report) return;
  const scenarios=report.benchmark.scenarios;
  const station=$('sim-station').value;
  $('sim-case').replaceChildren(...scenarios.flatMap((s,i)=>{
    if (s.station!==station) return [];
    const option=elm('option',s.day+' · '+s.arrival.slice(11,16)+' · '+stationLabel(report,s.origin)+' → '+stationLabel(report,s.destination));
    option.value=i;
    return [option];
  }));
  renderSimulation();
}

function renderSimulation() {
  const report=selectedReport();
  if (!report) return;
  const s=report.benchmark.scenarios[Number($('sim-case').value)];
  if (!s) return;
  const limit=Number($('threshold').value)/100;
  $('threshold-text').textContent=pct(limit);
  const alert=s.probability>=limit;
  const scenario=$('scenario');
  const description=alert
    ? s.fallback_minutes==null ? 'Vérifier les itinéraires de repli' : 'Considérer le départ suivant'
    : 'Conserver la correspondance prévue';
  const rows=[
    ['Train entrant',s.arr_train],['Train sortant',s.dep_train],
    ['Marge prévue',fixed(s.margin,1)+' min'],
    ['Risque selon la référence',pct(s.reference_probability)],
    ['Départ de repli planifié',s.fallback_minutes==null?'—':'+'+n(s.fallback_minutes)+' min']
  ];
  const stats=elm('dl');
  for (const [k,v] of rows) stats.append(elm('dt',k),elm('dd',v));
  const archive=report===german;
  const outcome=archive ? 'Marge reconstituée selon l’archive DB' : 'Marge constatée';
  const details=elm('details');
  details.append(elm('summary',archive ? 'Voir l’issue reconstituée' : 'Voir ce qui s’est produit'),
    elm('p',(s.missed?'Correspondance irréalisable':'Correspondance réalisable')+' sous l’hypothèse des cinq minutes. '+outcome+' de '+fixed(s.actual_margin,1)+' min.','note'));
  $('sim-foot').textContent=archive
    ? 'Cas issu du test chronologique. Les révisions DB sont horodatées à la minute.'
    : 'La simulation prend une marge minimale de cinq minutes à la gare.';
  scenario.replaceChildren(elm('h3',description),elm('div',pct(s.probability),'risk'),
    elm('small','Risque estimé · '+report.benchmark.champion_name),stats,details);
}

$('planner').addEventListener('submit',async e=>{
  e.preventDefault();
  const out=$('route-result');
  const submit=e.currentTarget.querySelector('button');
  submit.disabled=true;
  out.replaceChildren(elm('p','Calcul en cours…'));
  try {
    const t=await openGraph();
    const [hour,minute]=$('departure-time').value.split(':').map(Number);
    const result=plan(t,Number($('origin').value),Number($('destination').value),hour*3600+minute*60);
    if (!result) {out.replaceChildren(elm('p','Aucun itinéraire trouvé pour ces communes et cette heure.')); return;}
    const list=elm('ol');
    for (const step of result.steps) {
      const service=step.service ? step.service[1]+' '+step.service[0]+' · ' : 'Marche · ';
      list.append(elm('li',service+formatTime(step.dep)+' '+t.stops[step.from][0]+' → '
        +formatTime(step.arr)+' '+t.stops[step.to][0]));
    }
    out.replaceChildren(elm('p','Arrivée à '+formatTime(result.time)),list,
      elm('p','Horaires planifiés et distance de marche estimée.','note'));
  } catch(error) {
    out.replaceChildren(elm('p',error.message));
  } finally {submit.disabled=false;}
});
$('country').addEventListener('change',()=>{renderCities();drawMap();});
$('city-search').addEventListener('input',renderCities);
$('archive').addEventListener('change',()=>{
  const url=new URL(location.href);
  if ($('archive').value==='allemagne') url.searchParams.set('archives','allemagne');
  else url.searchParams.delete('archives');
  history.replaceState(null,'',url);
  renderReport();
});
$('analysis-country').addEventListener('change',renderStations);
$('sim-station').addEventListener('change',listCases);
$('sim-case').addEventListener('change',renderSimulation);
$('threshold').addEventListener('input',renderSimulation);
window.addEventListener('hashchange',showTab);
window.addEventListener('resize',drawCharts);

async function start() {
  showTab();
  const [updates,updatedModel,localNet,localModel,updatedGerman,localGerman]=await Promise.all([
    optional(remote,'network.json'),optional(remote,'model.json'),
    optional(local,'network.json'),optional(local,'model.json'),
    optional(germanRemote,'germany.json'),optional(local,'germany.json')
  ]);
  network=localNet;
  model=localModel;
  if (updates?.schema === 1 && (!network || updates.date>=network.date)) {
    network=updates;
    networkBase=remote;
  }
  if (updatedModel?.schema===1 && (!model || updatedModel.updated_at>=model.updated_at)) model=updatedModel;
  german=[updatedGerman,localGerman].filter(r=>r?.schema===1 && r.evidence_level==='post_event_archive'
    && r.benchmark?.status==='evaluated').sort((a,b)=>b.updated_at.localeCompare(a.updated_at))[0];
  if (german && (!model || new URLSearchParams(location.search).get('archives')==='allemagne')) {
    $('archive').value='allemagne';
  }
  $('archive').querySelector('[value="regional"]').disabled=!model;
  geography=await optional(networkBase,'geography.json');
  renderNetwork();
  if (!network) $('snapshot').textContent='Horaires en attente de publication';
  if (selectedReport()) {
    renderReport();
  } else {
    $('model-note').textContent='La comparaison sera affichée après un entraînement validé.';
    $('sim-foot').textContent='Aucun modèle publié.';
  }
  const credits=$('credits');
  credits.replaceChildren(
    elm('p','Périmètre et carte © SIG-GR et producteurs nationaux. Les résultats mesurent la faisabilité horaire, avec une marge de transfert de cinq minutes.'),
    link('Communes SIG-GR', 'https://data.public.lu/fr/datasets/municipalities-in-the-greater-region-2026/'),
    ...[...(model?.inputs || []),...(german?.inputs || [])].map(x=>link(x.license ? x.label+' · '+x.license : x.label,x.url)),
    link('Code et méthodologie','https://github.com/Simo-Mesbahi/grande-region-mobility-lab')
  );
  showTab();
}

start().catch(error=>{$('snapshot').textContent='Données indisponibles · '+error.message;});
