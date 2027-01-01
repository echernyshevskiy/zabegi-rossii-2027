const publishedRaces=races.slice();
const archiveLoads=new Map();
const archiveIds=new Set();
const raceEndTimes=new WeakMap();
let catalogRaces=publishedRaces;
let pastPeriod=false, upcomingMonth='', pastMonth=0, archiveState='';

function raceIsPast(race,now=registrationNow) {
  if (!raceEndTimes.has(race)) {
    const offset=raceOffset(race)||'+03:00';
    raceEndTimes.set(race,Date.parse(race.end+'T23:59:59.999'+offset)+1);
  }
  return now>=raceEndTimes.get(race);
}

function activeArchiveMonths() {
  const available=new Set(Object.keys(archiveManifest?.months||{}).map(Number));
  for (const race of publishedRaces) {
    if (!raceIsPast(race)) continue;
    for (let month=monthOf(race.start);month<=monthOf(race.end);month++) available.add(month);
  }
  return [...available].sort((a,b)=>b-a);
}

function savedArchiveMonth() {
  let latest=0;
  for (const id of activeSavedRaces().keys()) {
    const race=byId.get(Number(id));
    const month=archiveManifest?.locations[id]||(race&&raceIsPast(race)?monthOf(race.end):0);
    latest=Math.max(latest,month);
  }
  return latest;
}

function loadArchiveMonth(month) {
  const source=archiveManifest?.months[month];
  if (!source) return Promise.resolve(true);
  if (archiveLoads.has(month)) return archiveLoads.get(month).promise;
  const load={state:'loading',records:[]};
  archiveLoads.set(month,load);
  load.promise=fetch(source).then(response=>{
    if (!response.ok) throw Error('archive');
    return response.json();
  }).then(records=>{
    if (!Array.isArray(records)) throw Error('archive');
    for (const record of records) {
      if (byId.has(record.id)) continue;
      races.push(record);
      byId.set(record.id,record);
      archiveIds.add(record.id);
    }
    load.records=records.map(record=>byId.get(record.id));
    indexOrganizers();
    const localRecords=new Map(load.records.filter(race=>savedRaces.has(String(race.id)))
      .map(race=>[String(race.id),savedRaces.get(String(race.id))]));
    if (localRecords.size) {
      for (const [id,entry] of ShortlistStorage.migrate(localRecords,load.records)) savedRaces.set(id,entry);
      writeShortlist(savedRaces);
    }
    load.state='ready';
    return true;
  }).catch(()=>{
    load.state='failed';
    return false;
  }).then(ok=>{
    if (pastPeriod&&pastMonth===month) refresh();
    return ok;
  });
  return load.promise;
}

function missingSavedArchiveMonths() {
  const months=new Set();
  for (const id of savedRaces.keys()) {
    const month=archiveManifest?.locations[id];
    if (month&&!byId.has(Number(id))) months.add(month);
  }
  return [...months];
}

function syncCatalogPeriod() {
  archiveState='';
  const selector=get('archive-month');
  const monthControl=controls.month;
  if (!pastPeriod) {
    catalogRaces=publishedRaces.filter(race=>!raceIsPast(race));
    return;
  }
  const available=activeArchiveMonths();
  const requested=Number(monthControl.value);
  pastMonth=available.includes(requested)?requested:available.includes(pastMonth)?pastMonth:available[0]||0;
  monthControl.value=pastMonth||'';
  selector.hidden=!available.length;
  const values=available.join(',');
  if (selector.dataset.months!==values) {
    selector.dataset.months=values;
    selector.replaceChildren(...available.map(month=>make('option',{value:month},months[month-1])));
  }
  selector.value=String(pastMonth);
  for (const option of monthControl.options) option.disabled=!available.includes(Number(option.value));
  const load=archiveLoads.get(pastMonth);
  if (archiveManifest?.months[pastMonth]&&!load) loadArchiveMonth(pastMonth);
  archiveState=archiveLoads.get(pastMonth)?.state||(!pastMonth?'empty':'');
  const newlyPast=publishedRaces.filter(race=>inMonth(race,pastMonth)&&raceIsPast(race));
  catalogRaces=[...newlyPast,...(load?.records||[])]
    .sort((a,b)=>a.start===b.start?b.id-a.id:a.start<b.start?1:-1);
}

function updateArchiveFeedback() {
  const message={loading:'Загружаем прошедшие забеги…',failed:'Не удалось загрузить прошедшие забеги.',
    empty:'В календаре пока нет прошедших забегов.'}[archiveState]||'';
  get('archive-status').textContent=message;
  get('archive-feedback').hidden=!message;
  get('archive-retry').hidden=archiveState!=='failed';
  if (message) {
    get('catalog-content').hidden=true;
    get('filter-recovery').hidden=true;
    get('result-count').textContent='';
  }
}

function setCatalogPeriod(past) {
  if (pastPeriod===past) return;
  if (past) {
    upcomingMonth=controls.month.value;
    controls.month.value=String((quickFilters.has('mine')&&savedArchiveMonth())||pastMonth||'');
  } else {
    for (const option of controls.month.options) option.disabled=false;
    controls.month.value=upcomingMonth;
    calendarMonth=Number(upcomingMonth)||(calendarToday.getFullYear()===calendarYear?calendarToday.getMonth()+1:1);
    get('archive-month').hidden=true;
  }
  pastPeriod=past;
  get('period-upcoming').setAttribute('aria-pressed',String(!past));
  get('period-past').setAttribute('aria-pressed',String(past));
  pointFilter=null;
  selected=[];
  agendaDay='';
  peek('');
  refresh();
}

get('period-upcoming').onclick=()=>setCatalogPeriod(false);
get('period-past').onclick=()=>setCatalogPeriod(true);
get('archive-month').onchange=event=>selectCalendarMonth(Number(event.target.value));
get('archive-retry').onclick=()=>{
  archiveLoads.delete(pastMonth);
  refresh();
  get('archive-month').focus({preventScroll:true});
};
