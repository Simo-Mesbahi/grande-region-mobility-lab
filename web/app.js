import {plan} from './router.js';
import {createI18n, resolveLanguage} from './i18n.js';
import {sourceIdForSeries, summarizeDataset} from './datasets.js';
import {alertComparison, rankErrors, compareSourceMix} from './insights.js';

const $ = (id) => document.getElementById(id);
const remote = 'https://raw.githubusercontent.com/Simo-Mesbahi/grande-region-mobility-lab/published-data/';
const germanRemote = remote.replace('published-data/', 'germany-data/');
const palette = ['#496285', '#a35423', '#078575', '#235be1', '#864580', '#bd3050', '#8e6204', '#3d702f'];
const local = './data/';
const languagePreference = 'mobility-language';
const reportUrls = new WeakMap();
let network, model, german, geography, graph, networkBase = local;
let dataState = 'loading';
let routeView;
let savedLanguage;
try {
  savedLanguage = localStorage.getItem(languagePreference);
} catch {
  // The URL still selects the language when browser storage is restricted.
}
let i18n = createI18n(resolveLanguage(new URLSearchParams(location.search).get('lang'), savedLanguage));
const selectedReport = () => $('archive').value === 'allemagne' ? german : model;
const title = s => String(s || '—').replace(/(^|[ -])\p{L}/gu, value => value.toLocaleUpperCase(i18n.locale));
const stationLabel = (report, key) => report.station_labels?.[key] ?? title(key);
const modelLabel = (id, name) => i18n.t('model.' + id, {}, name);
const countryLabel = code => i18n.t('country.' + code, {}, code);
const sourceLabel = input => i18n.t('source.' + input.id, {}, input.label);
const seriesLabel = name => sourceLabel({id:sourceIdForSeries(name),label:name});
const sourceLicence = input => input.id === 'infrabel' ? i18n.t('producerLicence') : input.license;

function renderLanguage() {
  document.documentElement.lang = i18n.code;
  $('language').value = i18n.code;
  const {t} = i18n;
  for (const element of document.querySelectorAll('[data-i18n]')) {
    element.textContent = t(element.dataset.i18n);
  }
  for (const attribute of ['aria-label', 'placeholder', 'content']) {
    const key = 'data-i18n-' + attribute;
    for (const element of document.querySelectorAll('[' + key + ']')) {
      element.setAttribute(attribute, t(element.getAttribute(key)));
    }
  }
  renderContent(true);
}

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
  const tabs = [...document.querySelectorAll('[data-tab]')];
  const active = tabs.some(tab=>tab.dataset.tab===name) ? name : 'reseau';
  $('content').dataset.page=active;
  $('archive-controls').hidden = active === 'reseau' || !german;
  $('snapshot').hidden = active !== 'reseau';
  for (const e of tabs) {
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
  const {n, pct} = i18n;
  const w = width-60, h = height-45;
  ctx.font='11px system-ui';
  ctx.textAlign='right';
  const x = t => 43 + t*w;
  const y = t => 10 + (1-t/limit)*h;
  for (let j=0;j<=4;j++) {
    const value = j*limit/4;
    ctx.strokeStyle='#e3ebf5';ctx.beginPath();ctx.moveTo(x(0),y(value));ctx.lineTo(x(1),y(value));ctx.stroke();
    ctx.fillStyle='#526783'; ctx.fillText(options.fraction ? pct(value,0) : n(Math.round(value)),x(0)-5,y(value)+4);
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
  const {date, pct} = i18n;
  if (!$('analyses').hidden) {
    const values=report.eda.daily;
    const max=Math.max(1,...values.map(v=>v.observed || 0));
    const steps=Math.max(1,values.length-1);
    lineChart('daily',[{color:palette[3],points:values.map((v,i)=>[i/steps,v.observed || 0])}],max,{
      labels:[0,.5,1].map(position=>[position,date(values[Math.round(position*steps)]?.date,'short')])
    });
  }
  if (!$('modeles').hidden) {
    const models=report.benchmark.models;
    const labels=[0,.25,.5,.75,1].map(value=>[value,pct(value,0)]);
    lineChart('pr',models.map((m,i)=>({color:palette[i],points:m.curve})),1,{fraction:true,labels});
    const winner=models.find(m=>m.id===report.benchmark.champion);
    lineChart('calibration',[{color:palette[3],points:winner.calibration.map(p=>[p.predicted,p.observed])}],1,
      {fraction:true,diagonal:true,dots:true,labels});
  }
}

function renderCities() {
  if (!network) return;
  const {t, locale, compare} = i18n;
  const searchKey = value => value.toLocaleLowerCase(locale).normalize('NFD').replace(/\p{Diacritic}/gu,'');
  const needle=searchKey($('city-search').value.trim());
  const country=$('country').value;
  const data=network.communes.filter(c=>(!country || c.country===country)
    && searchKey(c.name).includes(needle));
  data.sort((a,b)=>a.country.localeCompare(b.country) || compare(a.name,b.name));
  $('cities').replaceChildren(...data.map(c=>row([c.name,countryLabel(c.country),
    c.kind==='national' ? countryLabel(c.country) : t('scope.'+c.kind, {}, '—'),
    elm('span',t(c.service?'recorded':'toVerify'),'tag '+(c.service?'good':'warn'))])));
}

function formatTime(seconds) {
  const {t,n} = i18n;
  const mins=Math.floor(seconds/60);
  const time=String(Math.floor(mins/60)%24).padStart(2,'0')+':'+String(mins%60).padStart(2,'0');
  const days=Math.floor(mins/1440);
  return days ? time+' ('+t('dayOffset',{days:n(days)})+')' : time;
}

async function openGraph() {
  if (graph) return graph;
  const response=await fetch(networkBase+'timetable.json.gz');
  if (!response.ok) throw Error('routeGraphUnavailable');
  const bytes=new Uint8Array(await response.arrayBuffer());
  const gzip=bytes[0]===31 && bytes[1]===139;
  graph=gzip ? await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).json()
             : JSON.parse(new TextDecoder().decode(bytes));
  if (graph.day!==network.date || graph.revision!==network.revision) {
    graph=null;
    throw Error('routeGraphMismatch');
  }
  return graph;
}

function renderNetwork() {
  const {t,n,date,compare} = i18n;
  if (!network) {
    $('snapshot').textContent=t(dataState);
    $('schedule-date').textContent=t('scheduledTimes');
    return;
  }
  metricbox('network-metrics',[
    [t('municipalitiesInScope'),n(network.communes.length)],
    [t('municipalitiesWithService'),n(network.communes.filter(c=>c.service).length)],
    [t('stops'),n(network.stops)],
    [t('scheduledSegments'),n(network.edges)]
  ]);
  const serviceDay=date(network.date);
  $('schedule-date').textContent=serviceDay+' · Europe/Luxembourg';
  $('snapshot').textContent=t('serviceDate',{date:serviceDay});
  $('feeds').replaceChildren(...network.feeds.map(x=>row([link(t('feed.'+x.id,{},x.label),x.source),countryLabel(x.country),
    elm('span',t('status.'+x.status,{},t('toVerify')),'tag '+(x.status==='ready'?'good':'warn')),n(x.edges),n(x.communes)])));
  const options=network.communes.map((c,i)=>({...c,i})).filter(c=>c.service)
    .sort((a,b)=>compare(a.name,b.name));
  for (const [id,initial] of [['origin','Arlon'],['destination','Luxembourg']]) {
    const select=$(id);
    const chosen=options.find(c=>String(c.i)===select.value) ?? options.find(c=>c.name===initial);
    select.replaceChildren(...options.map(c=>{
      const o=elm('option',c.name+' · '+c.country);
      o.value=c.i;
      o.selected=c===chosen;
      return o;
    }));
  }
  renderCities();
}

function renderEda() {
  const report=selectedReport();
  const {t,n,pct,minutes,days}=i18n;
  const archive=Boolean(report && report===german);
  const description=t(archive?'archivedStops':'recordedStops');
  $('recorded-activity-title').textContent=description;
  $('daily').setAttribute('aria-label',t('perDay',{label:description}));
  $('analysis-country-control').hidden=archive;
  $('analysis-period').textContent=report ? testPeriod(report.benchmark.splits.test) : t('loading');
  if (!report) return;
  const e=report.eda;
  $('heat-caption').textContent='';
  metricbox('eda-metrics',[
    [t('rebuiltTransfers'),n(e.paired)],
    [t(archive?'insufficientDb':'insufficientObserved'),n(e.missed)],
    [t(archive?'coverageRate':'observedRate'),
      archive ? pct(report.evidence.eligible_pairs/report.evidence.planned_pairs) : pct(e.missed_rate)],
    [t('arrivalDelayP90'),minutes(e.inbound_p90)]
  ]);
  $('margin').replaceChildren(...e.margin_bands.map(item=>{
    const bar=elm('div',null,'bar');
    const fill=elm('progress',null,'fill');
    fill.max=100;fill.value=item.rate*100;
    fill.setAttribute('aria-label',item.band+' · '+t('observations',{count:n(item.n)}));
    bar.append(elm('span',item.band),fill,elm('strong',pct(item.rate)));
    return bar;
  }));
  const heat = new Map(e.heatmap.map(cell=>[cell[0]+'/'+cell[1],cell]));
  $('heat').replaceChildren();
  const head=elm('tr');
  head.append(elm('th',t('day')));
  for(let i=5;i<24;i++) head.append(elm('th',formatTime(i*3600)));
  $('heat').append(head);
  days.forEach((day,i)=>{
    const line=elm('tr');
    line.append(elm('th',day));
    for(let hour=5;hour<24;hour++){
      const cell=heat.get(i+'/'+hour);
      const data=cell ? t('heatValue',{rate:pct(cell[3]),count:n(cell[2])}) : t('noObservations');
      const b=elm('button',data);
      b.type='button';
      b.dataset.level=cell ? String(Math.min(5,Math.max(1,Math.ceil(cell[3]*24)))) : '0';
      b.title=day+' '+formatTime(hour*3600)+' · '+data;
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
  const {n, pct, minutes} = i18n;
  const country=report===german ? 'DE' : $('analysis-country').value;
  $('stations').replaceChildren(...report.eda.stations.filter(x=>!country || x.country===country).map(x=>
    row([stationLabel(report,x.station),countryLabel(x.country),n(x.days),n(x.n),minutes(x.p90_delay),pct(x.rate)])));
}

function showSourceCounts(counts) {
  if (!counts || !Object.keys(counts).length) return '—';
  const list=elm('div',null,'source-mix');
  for (const [name,n] of Object.entries(counts)) list.append(elm('span',seriesLabel(name)+' · '+i18n.n(n)));
  return list;
}

function coverageRiskRange(data) {
  const {pct}=i18n;
  if (!data.planned) return '—';
  return pct(data.missed/data.planned)+' – '+pct((data.missed+data.planned-data.labelled)/data.planned);
}

function renderCoverage(report = selectedReport()) {
  const audit=report?.coverage;
  $('coverage-audit').hidden=!audit;
  if (!audit) return;
  const {t,date,n,pct}=i18n;
  const dimension=$('coverage-group').value;
  const groupLabels={
    source:seriesLabel,
    month:key=>date(key+'-01','month'),
    station:key=>stationLabel(report,key),
    hour:key=>formatTime(Number(key)*3600),
    margin:key=>key+' min',
  };
  metricbox('coverage-metrics',[
    [t('coveragePlanned'),n(audit.planned)],
    [t('coverageShare'),pct(audit.labelled/audit.planned)],
    [t('coverageUnknown'),n(audit.planned-audit.labelled)],
    [t('coverageBounds'),coverageRiskRange(audit)],
  ]);
  $('coverage-gaps').textContent=t('coverageGaps',{
    arrival:n(audit.missing.arrival),departure:n(audit.missing.departure),both:n(audit.missing.both),
  });
  $('coverage-rows').replaceChildren(...(audit.groups[dimension]??[]).map(entry=>{
    const share=elm('div',null,'dataset-share');
    const bar=elm('progress',null,'fill');
    bar.max=entry.planned;
    bar.value=entry.labelled;
    bar.setAttribute('aria-hidden','true');
    share.append(bar,elm('span',pct(entry.labelled/entry.planned)));
    return row([groupLabels[dimension](entry.key),n(entry.planned),n(entry.labelled),share,
      pct(entry.labelled?entry.missed/entry.labelled:null),coverageRiskRange(entry)]);
  }));
}

function renderDatasets(report) {
  const {t,date,n,pct}=i18n;
  const data=summarizeDataset(report);
  $('dataset-content').hidden=!data;
  const reportLink=$('dataset-report');
  const url=report && reportUrls.get(report);
  reportLink.hidden=!url;
  if (!data) {
    $('dataset-version').textContent=t(dataState==='loading'?'loading':'noPublishedModel');
    return;
  }

  const benchmark=report.benchmark;
  $('dataset-version').textContent=t('datasetVersion',{
    model:modelLabel(benchmark.champion,benchmark.champion_name),
    date:date(report.updated_at?.slice(0,10)),
  });
  if (url) reportLink.href=url;

  metricbox('dataset-metrics',[
    [t('datasetTrainingCount'),n(data.training)],
    [t('rebuiltTransfers'),n(data.reconstructed)],
    [t('testCases'),n(data.test)],
    [t('datasetStations'),n(data.stations)],
  ]);

  $('dataset-sources').replaceChildren(...data.sources.map(({input,role,transfers})=>{
    const citation=elm('div');
    citation.append(link(sourceLabel(input),input.url));
    const licence=sourceLicence(input);
    if (licence) citation.append(elm('small',licence,'dataset-licence'));
    let period='—';
    if (input.months?.length) {
      period=[...input.months].sort().map(month=>date(month+'-01','month')).join(' · ');
    } else if (input.start && input.end) {
      period=date(input.start,'compact')+' – '+date(input.end,'compact');
    }
    return row([citation,t(role),period,n(input.files),n(input.raw_rows),n(transfers)]);
  }));

  $('dataset-stages').replaceChildren(...data.stages.map(stage=>{
    const share=elm('div',null,'dataset-share');
    const bar=elm('progress',null,'fill');
    bar.max=data.total || 1;
    bar.value=stage.n;
    bar.setAttribute('aria-hidden','true');
    share.append(bar,elm('span',pct(data.total ? stage.n/data.total : null)));
    return row([t('split.'+stage.key),date(stage.from,'compact'),date(stage.to,'compact'),n(stage.n),n(stage.missed),share,
      showSourceCounts(stage.sources)]);
  }));

  $('dataset-target').textContent=t('datasetTargetDefinition',{minutes:n(benchmark.minimum_transfer_minutes)});
  $('dataset-evidence').textContent=t(report===german?'datasetGermanEvidence':'datasetRegionalEvidence');
}

function renderModels() {
  const report=selectedReport();
  const {t,date,n,fixed,pct}=i18n;
  const archive=Boolean(report && report===german);
  $('cohort-title').textContent=t(archive?'cohortGermanStation':'cohortCountry');
  $('cohort-label').textContent=t(archive?'station':'country');
  $('benchmark-summary').hidden=!report;
  $('benchmark-period').textContent=report ? testPeriod(report.benchmark.splits.test) : t('loading');
  $('decision-card').hidden=!report?.benchmark.diagnostics?.budgets?.length;
  if (!report) {
    $('model-note').textContent=t(dataState==='loading'?'loading':'modelPending');
    return;
  }
  const b=report.benchmark;
  $('champion').textContent=modelLabel(b.champion,b.champion_name);
  $('detailed-budget-col').textContent=t('fixedBudgetColumn',{rate:pct(b.alert_budget,0)});
  const winner=b.models.find(m=>m.id===b.champion);
  const reference=b.models.find(m=>m.id==='reference');
  $('summary-brier').textContent=fixed(winner.test.brier,4);
  $('summary-ap').textContent=fixed(winner.test.ap,4);
  const gain=reference.test.brier ? (reference.test.brier-winner.test.brier)/reference.test.brier : 0;
  $('summary-brier-gain').textContent=t('relativeBrierGain',{gain:signed(gain,pct)});
  const detailed=$('score-details');
  const layout=$('decision-card').hidden ? 'legacy' : 'ranked';
  if (detailed.dataset.layout!==layout) {
    detailed.open=layout==='legacy';
    detailed.dataset.layout=layout;
  }
  if (layout==='ranked') {
    const selection=$('decision-budget');
    const value=Number(selection.value)||Math.round(b.alert_budget*100);
    selection.replaceChildren(...b.diagnostics.budgets.map(budget=>{
      const option=elm('option',pct(budget.percent/100,0));
      option.value=budget.percent;
      option.selected=budget.percent===value;
      return option;
    }));
    renderDecision();
  }
  const compareLightgbm=b.models.some(m=>m.lightgbm_comparison);
  $('lightgbm-comparison').hidden=!compareLightgbm;
  $('models').replaceChildren(...b.models.map(m=>{
    const values=[
      m.id===b.champion ? elm('strong',modelLabel(m.id,m.name)) : modelLabel(m.id,m.name),
      fixed(m.selection.brier,4),fixed(m.test.brier,4),fixed(m.test.ap,4),fixed(m.test.roc_auc,4),
      n(m.test.caught)+' / '+n(m.test.missed)+' · '+pct(m.test.recall_at_budget)
    ];
    if (compareLightgbm) {
      const comparison=m.lightgbm_comparison;
      const gain=comparison ? fixed(comparison.brier_gain,5) : '—';
      const bounds=comparison?.interval?.map(value=>fixed(value,5));
      values.push(bounds ? gain+' ['+bounds.join(' – ')+']' : gain);
    }
    return row(values);
  }));
  const ci=b.delta_brier_ci;
  const intervalKey=b.robustness?.bootstrap_days===7?'brierWeeklyInterval':'brierGain';
  $('model-note').textContent=t('alertBudget',{rate:pct(b.alert_budget)})
    +(ci ? ' '+t(intervalKey,{level:pct(.95,0),low:fixed(ci[0],4),high:fixed(ci[1],4)}) : '');
  $('model-legend').replaceChildren(...b.models.map((m,i)=>{
    const e=elm('span');
    const dot=elm('i',null,'swatch'); dot.classList.add('model-color-'+i);
    e.append(dot,modelLabel(m.id,m.name)); return e;
  }));
  $('splits').replaceChildren(...Object.entries(b.splits).map(([name,s])=>
    row([t('split.'+name),date(s.from,'compact'),date(s.to,'compact'),n(s.days),n(s.n),n(s.missed)])));
  const groups=b.cohorts.filter(x=>x.dimension===(archive ? 'station' : 'country'));
  const performance=c=>row([archive ? stationLabel(report,c.name) : countryLabel(c.name),n(c.n),n(c.missed),fixed(c.brier,4),fixed(c.reference_brier,4),fixed(c.ap,4)]);
  $('cohorts').replaceChildren(...(archive ? groups.map(performance) : ['LU','BE','FR'].map(code=>{
    const c=groups.find(g=>g.name===code);
    return c ? performance(c) : row([countryLabel(code),t('noTestCases'),'—','—','—','—']);
  })));
}

function testPeriod(test) {
  const {t,date,n}=i18n;
  return t('datedTestVolume',{from:date(test.from,'compact'),to:date(test.to,'compact'),count:n(test.n)});
}

function signed(value, format) {
  return (value>0 ? '+' : '')+format(value);
}

function rankingBar(label, count, maximum, result, primary = false) {
  const bar=elm('li',null,primary ? 'rank-row primary' : 'rank-row');
  const meter=elm('progress',null,'rank-meter');
  meter.max=Math.max(1,maximum);
  meter.value=count;
  meter.setAttribute('aria-hidden','true');
  bar.append(elm('span',label),meter,elm('strong',result));
  return bar;
}

function renderDecision() {
  const benchmark=selectedReport()?.benchmark;
  if (!benchmark) return;
  const comparison=alertComparison(benchmark,$('decision-budget').value);
  if (!comparison) return;
  const {t,n,pct,locale}=i18n;
  const {rows,selected,reference,n:total,missed,alerts,leaders}=comparison;
  const names=new Intl.ListFormat(locale).format(leaders.map(model=>modelLabel(model.id,model.name)));
  $('decision-leader').textContent=t(leaders.length===1 ? 'budgetLeader' : 'budgetLeaders',{
    model:names,caught:n(leaders[0].caught),missed:n(missed),alerts:n(alerts),cases:n(total),
  });
  const name=modelLabel(selected.id,selected.name);
  const delta=selected.caught-reference.caught;
  $('decision-metrics').replaceChildren(
    elm('p',t('selectedAlertSummary',{model:name}),'decision-name'),
    elm('strong',n(selected.caught),'decision-value'),
    elm('p',t('caughtOutOf',{missed:n(missed),recall:pct(selected.recall)})),
    elm('p',t('gainInCases',{delta:signed(delta,n),baseline:n(reference.caught)}),'decision-delta'),
    elm('p',t('alertQuality',{false:n(selected.falseAlerts),precision:pct(selected.precision)}),'decision-foot'),
  );
  $('decision-ranking').replaceChildren(...rows.map(entry=>
    rankingBar(modelLabel(entry.id,entry.name),entry.caught,missed,n(entry.caught)+' · '+pct(entry.recall),
      entry.id===benchmark.champion)
  ));
}

function errorGroupName(report, field, name) {
  if (field==='station') return stationLabel(report,name);
  if (field==='source') return seriesLabel(name);
  if (field==='margin_band') return name+' '+i18n.t('minuteUnit');
  if (field==='hour') return formatTime(Number(name)*3600);
  return i18n.date(name,'compact');
}

function renderErrorGroups() {
  const report=selectedReport();
  const data=report?.benchmark.diagnostics;
  if (!data) return;
  const {t,n,pct}=i18n;
  const field=$('error-dimension').value;
  const focus=$('error-focus').value;
  const label=focus==='uncaught' ? t('unflaggedMisses') : t('falseAlerts');
  const ranked=rankErrors(data.error_slices[field],focus);
  const total=ranked.reduce((sum,item)=>sum+item[focus],0);
  const top=ranked.filter(item=>item[focus]>0).slice(0,5);
  const name=group=>errorGroupName(report,field,group.name);
  $('error-takeaway').textContent=top.length ? t('errorTakeaway',{
    group:name(top[0]),count:n(top[0][focus]),share:pct(top[0][focus]/total),all:n(total),
  }) : t('noErrorsForMeasure',{metric:label});
  $('error-ranking').replaceChildren(...top.map(group=>
    rankingBar(name(group),group[focus],total,n(group[focus])+' · '+pct(group[focus]/total))
  ));
  $('error-rows').replaceChildren(...ranked.map(group=>row([
    name(group),n(group.n),n(group.missed),n(group.uncaught),n(group.false_alerts),
    pct(group.missed/group.n),pct(group.risk),
  ])));
}

function renderHoldoutDiagnostics(report) {
  const benchmark=report?.benchmark;
  const data=benchmark?.diagnostics;
  $('holdout-diagnostics').hidden=!data;
  if (!data) return;
  const {t,n,pct}=i18n;
  const policy=benchmark.robustness.fixed_thresholds[benchmark.champion];
  const missed=benchmark.splits.test.missed;
  const name=modelLabel(benchmark.champion,benchmark.champion_name);
  $('error-policy').textContent=t('errorPolicy',{model:name,threshold:pct(policy.threshold,2),rate:pct(policy.alert_rate)});
  metricbox('error-metrics',[
    [t('unflaggedMisses'),n(missed-policy.caught)],
    [t('falseAlerts'),n(policy.alerts-policy.caught)],
    [t('caughtCases'),pct(policy.recall)],
  ]);
  renderErrorGroups();

  const patterns=data.delay_patterns.slice().sort((a,b)=>b.missed-a.missed);
  const patternName=pattern=>t('pattern.'+pattern.name);
  $('pattern-rows').replaceChildren(...patterns.map(pattern=>row([
    patternName(pattern),n(pattern.missed)+' · '+pct(pattern.missed/missed),
    n(pattern.missed-pattern.caught),
  ])));
  $('delay-pattern-summary').textContent=patterns.length ? t('delayPatternSummary',{
    pattern:patternName(patterns[0]),count:n(patterns[0].missed),share:pct(patterns[0].missed/missed),
  }) : '';

  const mix=compareSourceMix(benchmark.splits.train,benchmark.splits.test);
  $('source-mix-rows').replaceChildren(...mix.map(item=>row([
    seriesLabel(item.source),pct(item.trainShare)+' · '+n(item.trainCount),
    pct(item.testShare)+' · '+n(item.testCount),
    t('pointChange',{points:signed(item.change*100,value=>i18n.fixed(value,1))}),
  ])));

  const territory=data.territories;
  const groupName=group=>territory.dimension==='station' ? stationLabel(report,group.name) : countryLabel(group.name);
  const territoryRows=territory.groups.slice().sort((a,b)=>b.n-a.n);
  const shifts=territoryRows.filter(group=>group.matched)
    .sort((a,b)=>Math.abs(b.adjusted-b.matched_missed/b.matched)-Math.abs(a.adjusted-a.matched_missed/a.matched));
  const shift=shifts[0];
  $('territory-label').textContent=t(territory.dimension);
  $('territory-insight').textContent=shift ? t('territoryInsight',{
    place:groupName(shift),observed:pct(shift.matched_missed/shift.matched),adjusted:pct(shift.adjusted),
    matched:n(territory.matched),total:n(territory.n),
  }) : t('territoryUnavailable');
  $('territory-method').textContent=shift ? t('territoryMethod',{
    profiles:n(territory.profiles),area:n(territory.minimum_area_cases),cell:n(territory.minimum_profile_cases),
    days:n(territory.block_days),
  }) : '';
  $('territory-rows').replaceChildren(...territoryRows.map(group=>row([
    groupName(group),n(group.n),pct(group.missed/group.n),
    group.matched ? n(group.matched)+' · '+pct(group.matched/group.n) : '—',
    group.matched ? pct(group.matched_missed/group.matched) : '—',
    group.interval ? pct(group.adjusted)+' ['+group.interval.map(value=>pct(value)).join(' – ')+']' : pct(group.adjusted),
  ])));
}

function renderRobustness(report) {
  const benchmark=report?.benchmark;
  const robustness=benchmark?.robustness;
  $('robustness').hidden=!robustness;
  if (!robustness) return;
  const {t,date,n,pct,fixed}=i18n;
  const candidateName=key=>modelLabel(key,benchmark.models.find(candidate=>candidate.id===key)?.name ?? key);
  $('walk-forward-rows').replaceChildren(...robustness.windows.map(window=>{
    const evaluation=window.evaluation;
    const period=date(evaluation.from,'compact')+' – '+date(evaluation.to,'compact');
    const gain=window.reference.brier-window.model.brier;
    return row([period,showSourceCounts(evaluation.sources),n(evaluation.n),fixed(window.model.ap,4),
      fixed(window.model.brier,4),fixed(window.reference.brier,4),elm('span',fixed(gain,4),'tag '+(gain>0?'good':'warn'))]);
  }));
  const wins=robustness.windows.filter(window=>window.model.brier<window.reference.brier).length;
  $('walk-forward-summary').textContent=robustness.windows.length
    ?t('walkForwardSummary',{wins:n(wins),windows:n(robustness.windows.length)}) : t('walkForwardUnavailable');

  const heldOut=robustness.held_out_stations;
  $('unseen-stations-card').hidden=!heldOut;
  if (heldOut) {
    $('unseen-stations-list').textContent=heldOut.stations.map(item=>stationLabel(report,item.station)).join(' · ');
    $('unseen-stations-policy').hidden=!heldOut.cold_start;
    if (heldOut.cold_start) $('unseen-stations-policy').textContent=t('unseenPolicy',{model:candidateName(heldOut.cold_start)});
    $('unseen-stations-rows').replaceChildren(...[[benchmark.champion,heldOut.model],['reference',heldOut.reference]].map(
      ([key,score])=>row([candidateName(key),n(score.n),fixed(score.brier,4),fixed(score.ap,4)])
    ));
  }

  $('fixed-policy-rows').replaceChildren(...Object.entries(robustness.fixed_thresholds).map(([key,score])=>
    row([candidateName(key),pct(score.threshold),pct(score.alert_rate),
      n(score.caught)+' / '+n(benchmark.splits.test.missed)+' · '+pct(score.recall)])
  ));
  $('station-support-rows').replaceChildren(...benchmark.cohorts.filter(item=>item.dimension==='support').map(item=>
    row([t('support.'+item.name),n(item.n),n(item.missed),fixed(item.brier,4),fixed(item.reference_brier,4),fixed(item.ap,4)])
  ));
  const policy=robustness.cold_start;
  $('cold-start-summary').hidden=!policy;
  if (policy) $('cold-start-summary').textContent=t('coldStartSummary',{
    count:n(policy.minimum_support),model:candidateName(policy.id),
  });
}

function renderReport(keepSelection = false) {
  const report=selectedReport();
  const {t,n}=i18n;
  renderDatasets(report);
  renderEda();
  renderCoverage(report);
  renderModels();
  renderHoldoutDiagnostics(report);
  renderRobustness(report);
  if (!report) {
    $('sim-foot').textContent=t(dataState==='loading'?'simRule':'noPublishedModel');
    return;
  }
  const archive=report===german;
  if (archive) {
    const {eligible_pairs, planned_pairs}=report.evidence;
    $('archive-evidence').textContent=t('archiveEvidence',{eligible:n(eligible_pairs),planned:n(planned_pairs)});
  } else {
    $('archive-evidence').textContent=t('regionalEvidence');
  }
  const stations=[...new Set(report.benchmark.scenarios.map(s=>s.station))];
  const preferred=keepSelection && $('sim-station').value || (archive ? 'trier hbf' : 'metz');
  $('sim-station').replaceChildren(...stations.map(s=>{
    const option=elm('option',stationLabel(report,s));
    option.value=s;
    option.selected=s===preferred;
    return option;
  }));
  listCases(keepSelection);
}

function listCases(keepSelection = false) {
  const report=selectedReport();
  if (!report) return;
  const {date}=i18n;
  const scenarios=report.benchmark.scenarios;
  const station=$('sim-station').value;
  const cases=$('sim-case');
  const previous=cases.value;
  cases.replaceChildren(...scenarios.flatMap((s,i)=>{
    if (s.station!==station) return [];
    const option=elm('option',date(s.day,'compact')+' · '+s.arrival.slice(11,16)+' · '+stationLabel(report,s.origin)+' → '+stationLabel(report,s.destination));
    option.value=i;
    option.selected=keepSelection && String(i)===previous;
    return [option];
  }));
  renderSimulation(keepSelection);
}

function renderSimulation(keepOutcome = false) {
  const report=selectedReport();
  if (!report) return;
  const {t,pct,minutes}=i18n;
  const caseId=$('sim-case').value;
  const s=caseId==='' ? null : report.benchmark.scenarios[Number(caseId)];
  if (!s) return;
  const limit=Number($('threshold').value)/100;
  $('threshold-text').textContent=pct(limit);
  const alert=s.probability>=limit;
  const scenario=$('scenario');
  const description=alert ? (s.fallback_minutes==null ? 'verifyAlternatives' : 'nextDeparture') : 'keepTransfer';
  const rows=[
    [t('inboundTrain'),s.arr_train],[t('outboundTrain'),s.dep_train],
    [t('plannedMargin'),minutes(s.margin)],
    [t('referenceRisk'),pct(s.reference_probability)],
    [t('fallbackDeparture'),s.fallback_minutes==null?'—':'+'+minutes(s.fallback_minutes,0)]
  ];
  const stats=elm('dl');
  for (const [k,v] of rows) stats.append(elm('dt',k),elm('dd',v));
  const archive=report===german;
  const details=elm('details');
  details.open=Boolean(keepOutcome && scenario.querySelector('details')?.open);
  const verdict=t(s.missed?'transferUnfeasible':'transferFeasible');
  const outcome=t(archive?'archiveMargin':'observedMargin',{time:minutes(s.actual_margin)});
  details.append(elm('summary',t(archive?'archiveOutcome':'observedOutcome')),elm('p',verdict+' '+outcome,'note'));
  $('sim-foot').textContent=t(archive?'simArchiveRule':'simRule');
  scenario.replaceChildren(elm('h3',t(description)),elm('div',pct(s.probability),'risk'),
    elm('small',t('estimatedRisk',{model:modelLabel(report.benchmark.champion,report.benchmark.champion_name)})),stats,details);
}

function renderRoute() {
  if (!routeView) return;
  const {t}=i18n;
  const out=$('route-result');
  if (routeView.message) {
    out.replaceChildren(elm('p',t(routeView.message)));
    return;
  }
  const {result,timetable}=routeView;
  const list=elm('ol');
  for (const step of result.steps) {
    const [line,mode]=step.service ?? ['', 'walk'];
    const transport=t('mode.'+mode,{},t('mode.other'));
    const service=line ? transport+' '+line : transport;
    list.append(elm('li',service+' · '+formatTime(step.dep)+' '+timetable.stops[step.from][0]+' → '
      +formatTime(step.arr)+' '+timetable.stops[step.to][0]));
  }
  out.replaceChildren(elm('p',t('routeArrival',{time:formatTime(result.time)})),list,elm('p',t('routeNote'),'note'));
}

function renderCredits() {
  const {t}=i18n;
  const sources=[...(model?.inputs || []),...(german?.inputs || [])];
  $('credits').replaceChildren(
    elm('p',t('credits')),
    link(t('boundarySource'), 'https://data.public.lu/fr/datasets/municipalities-in-the-greater-region-2026/'),
    ...sources.map(source=>{
      const label=sourceLabel(source);
      const licence=sourceLicence(source);
      return link(licence ? label+' · '+licence : label, source.url);
    }),
    link(t('codeSource'),'https://github.com/Simo-Mesbahi/grande-region-mobility-lab')
  );
}

function renderContent(keepSelection = false) {
  renderNetwork();
  renderReport(keepSelection);
  renderRoute();
  renderCredits();
  showTab();
}

$('planner').addEventListener('submit',async e=>{
  e.preventDefault();
  const submit=e.currentTarget.querySelector('button');
  const [hour,minute]=$('departure-time').value.split(':').map(Number);
  const origin=Number($('origin').value);
  const destination=Number($('destination').value);
  submit.disabled=true;
  routeView={message:'routeCalculating'};
  renderRoute();
  try {
    const timetable=await openGraph();
    const result=plan(timetable,origin,destination,hour*3600+minute*60);
    routeView=result ? {result,timetable} : {message:'routeNoMatch'};
  } catch(error) {
    const expectedErrors=['routeGraphUnavailable','routeGraphMismatch'];
    routeView={message:expectedErrors.includes(error.message) ? error.message : 'routeUnavailable'};
  } finally {
    renderRoute();
    submit.disabled=false;
  }
});
$('country').addEventListener('change',()=>{renderCities();drawMap();});
$('city-search').addEventListener('input',renderCities);
$('language').addEventListener('change',e=>{
  i18n=createI18n(e.currentTarget.value);
  try {
    localStorage.setItem(languagePreference,i18n.code);
  } catch {
    // Sharing the URL is still possible without local storage.
  }
  const url=new URL(location.href);
  url.searchParams.set('lang',i18n.code);
  history.replaceState(null,'',url);
  renderLanguage();
});
$('archive').addEventListener('change',()=>{
  const url=new URL(location.href);
  if ($('archive').value==='allemagne') url.searchParams.set('archives','allemagne');
  else url.searchParams.delete('archives');
  history.replaceState(null,'',url);
  renderReport();
  drawCharts();
});
$('archive-proof').open=!matchMedia('(max-width: 640px)').matches;
$('analysis-country').addEventListener('change',renderStations);
$('coverage-group').addEventListener('change',()=>renderCoverage());
$('decision-budget').addEventListener('change',renderDecision);
$('error-dimension').addEventListener('change',renderErrorGroups);
$('error-focus').addEventListener('change',renderErrorGroups);
$('sim-station').addEventListener('change',()=>listCases());
$('sim-case').addEventListener('change',()=>renderSimulation());
$('threshold').addEventListener('input',()=>renderSimulation(true));
window.addEventListener('hashchange',showTab);
window.addEventListener('resize',drawCharts);

async function start() {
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
  if (model) reportUrls.set(model,(model===updatedModel ? remote : local)+'model.json');
  if (german) reportUrls.set(german,(german===updatedGerman ? germanRemote : local)+'germany.json');
  if (german && (!model || new URLSearchParams(location.search).get('archives')==='allemagne')) {
    $('archive').value='allemagne';
  }
  $('archive').querySelector('[value="regional"]').disabled=!model;
  geography=await optional(networkBase,'geography.json');
  dataState='waitingForSchedules';
  renderContent();
}

renderLanguage();
start().catch(()=>{
  dataState='dataUnavailable';
  $('snapshot').textContent=i18n.t(dataState);
  renderDatasets(selectedReport());
});
