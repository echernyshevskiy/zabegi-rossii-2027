const registrationStates={open:'Регистрация открыта',soldout:'Лимит исчерпан',closed:'Регистрация закрыта',planned:'Регистрация ожидается',unknown:'Статус регистрации уточняется'};
const quickFilters=new Set();
let activeFilters=new Map();
let filterOrder=[];
const quickLabels={registration:'Регистрация открыта',registrationUpcoming:'Регистрация скоро откроется',
  weekend:'В выходные',supportPoint:'Есть наша точка поддержки',teamWant:'Хотят наши атлеты',teamRun:'Бегут наши атлеты'};
// Civil offsets for the regions in this edition.
const raceUtcOffsets={
  KGD:'+02:00',AD:'+03:00',CR:'+03:00',DA:'+03:00',IVA:'+03:00',KB:'+03:00',KC:'+03:00',KDA:'+03:00',
  KLU:'+03:00',KO:'+03:00',KOS:'+03:00',KR:'+03:00',LEN:'+03:00',LIP:'+03:00',ME:'+03:00',MOS:'+03:00',
  MOW:'+03:00',MUR:'+03:00',NGR:'+03:00',NIZ:'+03:00',PSK:'+03:00',ROS:'+03:00',SIR:'+03:00',SPE:'+03:00',
  STA:'+03:00',TA:'+03:00',TUL:'+03:00',TVE:'+03:00',VGG:'+03:00',VLA:'+03:00',VOR:'+03:00',YAR:'+03:00',
  AST:'+04:00',SAM:'+04:00',UD:'+04:00',BA:'+05:00',CHE:'+05:00',ORE:'+05:00',PER:'+05:00',SVE:'+05:00',OMS:'+06:00',
  AL:'+07:00',ALT:'+07:00',KEM:'+07:00',KK:'+07:00',KYA:'+07:00',NVS:'+07:00',IRK:'+08:00',KHA:'+10:00',PRI:'+10:00',
  CHU:'+12:00',KAM:'+12:00'
};
let registrationNow=new Date();
let shortlistOrigin=null;
const stableKey=race=>String(race.id);
const legacyRaceKey=race=>[race.start,race.region,race.name].join('|');
const calendarRaceKeys=new Map(Object.entries(legacyRaceIds).map(([key,id])=>[id,key]));
const utf8=new TextEncoder();
const savedRaces=readShortlist();
function readShortlist() {
  try {return ShortlistStorage.read(localStorage,races,legacyRaceIds);} catch {return new Map();}
}
function writeShortlist(saved) {
  try {return ShortlistStorage.write(localStorage,saved);} catch {return false;}
}
function civilDate(date) {return new Date(date+'T00:00:00Z');}
function dateLabel(date,includeYear=false) {
  const [year,month,day]=date.split('-').map(Number);
  return day+' '+genMonths[month-1]+(includeYear||year!==2027?' '+year:'');
}
function hasUpcomingRegistration(info,reference) {
  if (info?.state!=='planned') return false;
  return info.opensOn?info.opensOn>=reference:Boolean(info.opensMonth&&info.opensMonth>=reference.slice(0,7));
}
function openingLabel(info,reference) {
  if (!info) return '';
  if (info.opensOn) {
    const date=dateLabel(info.opensOn);
    if (info.state!=='planned') return 'Старт регистрации '+date;
    return (hasUpcomingRegistration(info,reference)?'Регистрация откроется ':'Открытие планировалось ')+date;
  }
  if (info.opensMonth) {
    const [year,month]=info.opensMonth.split('-').map(Number);
    const locative=['январе','феврале','марте','апреле','мае','июне','июле','августе','сентябре','октябре','ноябре','декабре'][month-1];
    if (info.state!=='planned') return 'Старт регистрации в '+locative+' '+year;
    return (hasUpcomingRegistration(info,reference)?'Регистрация в ':'Открытие планировалось в ')+locative+' '+year;
  }
  return '';
}
function registrationPresentation(race,now=registrationNow) {
  const info=race.detail||{};
  if (info.cancelled===true) return {state:'closed',upcoming:false,className:'',label:'Старт отменён',scheduleNote:'Отмена опубликована организатором',reminderDate:'',check:null};
  const offset=raceUtcOffsets[race.region]||'+03:00';
  const minutes=Number(offset.slice(1,3))*60+Number(offset.slice(4));
  const local=new Date(now.valueOf()+(offset[0]==='-'?-1:1)*minutes*60000).toISOString();
  const date=local.slice(0,10), time=local.slice(11,16);
  const started=date>race.start||date===race.start&&info.slots?.some(slot=>
    slot.audience!=='kids'&&slot.time&&(slot.date||race.start)===date&&time>=slot.time);
  const pastDeadline=info.deadline&&(date>info.deadline||
    date===info.deadline&&info.deadlineTime&&time>=info.deadlineTime);
  const reported=info.state||'unknown';
  const closed=started||pastDeadline;
  const opening=closed?'':openingLabel(info,date);
  const upcoming=!closed&&hasUpcomingRegistration(info,date);
  const stalePlan=reported==='planned'&&opening&&!upcoming;
  const state=closed?'closed':stalePlan?'unknown':reported;
  const className=state==='soldout'?'source-soldout':(state==='open'||upcoming?'source-open':'');
  const check=info.registrationCheck;
  return {state,upcoming,className,label:upcoming?opening:registrationStates[state],
    scheduleNote:upcoming?'':opening,reminderDate:upcoming?info.opensOn:'',
    check:!closed&&!stalePlan&&check?.state===state?check:null};
}
function distanceLabel(km) {
  return km<1?nf.format(km*1000)+' м':nf.format(km)+' км';
}
function minutesLabel(minutes) {
  if (minutes<60) return minutes+' мин';
  const hours=Math.floor(minutes/60);
  return hours+' ч'+(minutes%60?' '+minutes%60+' мин':'');
}
function includesWeekend(race) {
  const day=civilDate(race.start);
  const end=civilDate(race.end);
  while (day<=end) {
    const weekday=day.getUTCDay();
    if (weekday===6||weekday===0) return true;
    day.setUTCDate(day.getUTCDate()+1);
  }
  return false;
}
function quickMatches(race) {
  if (quickFilters.has('registration')&&registrationPresentation(race).state!=='open') return false;
  if (quickFilters.has('registrationUpcoming')&&!registrationPresentation(race).upcoming) return false;
  if (quickFilters.has('supportPoint')&&!supportPointMatches(race)) return false;
  return (!quickFilters.has('weekend')||includesWeekend(race))&&matchesTeamFilters(race);
}
function hasSupportPoint(race) {
  return teamConfig?raceSupportPoints(race).length>0:raceHasSupportPoint(race)||Boolean(race.detail?.slots?.some(option=>option.supportPoint===true));
}
function matchesSelectedCourse(race,option) {
  return option.audience!=='kids'&&matchesDistance(option.km)&&
    (!quickFilters.has('supportPoint')||raceHasSupportPoint(race)||distanceHasSupportPoint(race,option));
}
function supportPointMatches(race) {
  if (!distanceIsFiltered()||raceHasSupportPoint(race)) return hasSupportPoint(race);
  return Boolean(race.detail?.slots?.some(option=>matchesSelectedCourse(race,option)));
}
function supportPointEmptyMessage() {
  if (teamConfig&&!teamReadState.snapshot) return teamReadState.phase==='unavailable'?
    'Данные о точках поддержки временно недоступны':'Загружаем данные о точках поддержки…';
  return races.some(hasSupportPoint)?'В этой выборке нет забегов с нашей точкой поддержки.':
    'Точки поддержки пока не отмечены.';
}
function filterEmptyMessage() {
  if (teamConfig&&quickFilters.has('supportPoint')&&!teamReadState.snapshot) return supportPointEmptyMessage();
  if (teamConfig&&(quickFilters.has('teamWant')||quickFilters.has('teamRun'))) {
    if (teamReadState.phase==='unavailable') return 'Общие отметки временно недоступны.';
    if (!teamReadState.snapshot) return 'Загружаем общие отметки…';
    return 'В этой выборке нет общих отметок команды.';
  }
  if (teamActivity===null) {
    const want=quickFilters.has('teamWant'), run=quickFilters.has('teamRun');
    if (want&&run) return 'В этой выборке нет ваших отметок.';
    if (want) return 'В этой выборке нет ваших отметок «Хочу пробежать».';
    if (run) return 'В этой выборке нет ваших отметок «Купил слот».';
  }
  if (controls.month.value&&!races.some(race=>inMonth(race,Number(controls.month.value)))) {
    return 'Старты в этом месяце ещё собираем.';
  }
  return quickFilters.has('supportPoint')?supportPointEmptyMessage():'';
}
function updateRegistrationClock() {
  const next=new Date();
  const changed=races.some(race=>{
    const before=registrationPresentation(race), after=registrationPresentation(race,next);
    return before.state!==after.state||before.label!==after.label||raceOptions(race).some(option=>
      priceValidity(option).expired!==priceValidity(option,next).expired)||
      (race.fieldChecks&&new Date(registrationNow.valueOf()+3*60*60000).toISOString().slice(0,10)!==
        new Date(next.valueOf()+3*60*60000).toISOString().slice(0,10));
  });
  registrationNow=next;
  if (changed) {
    refresh();
    drawShortlist();
  }
}
function matchesTeamFilters(race) {
  const wants=quickFilters.has('teamWant'), runs=quickFilters.has('teamRun');
  if (!wants&&!runs) return true;
  const {want,run}=teamMarks(race);
  return (wants&&want>0)||(runs&&run>0);
}
function teamMarks(race) {
  const key=stableKey(race);
  if (teamActivity!==null) return teamActivity[key]||teamActivity[legacyRaceKey(race)]||{};
  return {want:Number(savedRaces.get(key)?.want===true),run:Number(boughtOptions(race).length>0)};
}
function teamLabel(race) {
  const {want,run}=teamMarks(race);
  if (teamActivity===null) return [want?'Вы хотите пробежать':'',run?'Вы отметили покупку слота':''].filter(Boolean).join('. ');
  return [want>0?'Хотят наши атлеты · '+want:'',run>0?'Бегут наши атлеты · '+run:''].filter(Boolean).join('. ');
}
function crossIcon() {
  const icon=svg('svg',{viewBox:'0 0 16 16','aria-hidden':'true'});
  icon.append(svg('path',{d:'M4 4l8 8M12 4l-8 8'}));
  return icon;
}
let filterUndo=null;
function filterSignature() {
  return JSON.stringify([Object.values(controls).map(control=>control.value),[...quickFilters].sort(),
    pointFilter?[pointFilter.label,[...pointFilter.ids].sort()]:null]);
}
function captureFilters() {
  return {values:Object.fromEntries(Object.entries(controls).map(([key,control])=>[key,control.value])),
    quick:[...quickFilters],point:pointFilter,selected:[...selected],order:[...filterOrder]};
}
function drawFilterChips() {
  if (filterUndo&&filterUndo.after!==filterSignature()) filterUndo=null;
  const entries=new Map();
  for (const [key,control] of Object.entries(controls)) {
    if (!control.value) continue;
    const label=key==='query'?'Поиск «'+control.value+'»':control.selectedOptions[0].textContent;
    entries.set(key,{label,value:control.value,remove:()=>{control.value='';},focus:control});
  }
  for (const button of document.querySelectorAll('.quick-filter')) {
    const key=button.dataset.filter;
    const pressed=quickFilters.has(key);
    button.setAttribute('aria-pressed',String(pressed));
    if (pressed) entries.set(key,{label:quickLabels[key],value:true,remove:()=>quickFilters.delete(key),focus:button});
  }
  if (pointFilter) entries.set('map-point',{label:'На карте · '+pointFilter.label,value:pointFilter,
    remove:()=>{pointFilter=null;selected=[];},focus:get('map-title')});
  filterOrder=filterOrder.filter(key=>entries.has(key));
  for (const [key,entry] of entries) {
    if (activeFilters.get(key)?.value!==entry.value) {
      filterOrder=filterOrder.filter(previous=>previous!==key);
      filterOrder.push(key);
    }
  }
  activeFilters=entries;
  for (const id of ['active-filters','catalog-filters']) {
    const panel=get(id);
    panel.hidden=!entries.size;
    panel.replaceChildren(...[...entries.entries()].map(([key,entry])=>{
      const button=make('button',{type:'button',class:'filter-chip','data-filter-key':key,
        'aria-label':'Снять фильтр '+entry.label},entry.label);
      button.append(crossIcon());
      button.onclick=()=>removeFilter(entry,id==='catalog-filters');
      return button;
    }));
  }
}
function removeFilter(entry,inCatalog=false) {
  entry.remove();
  refresh();
  const target=inCatalog?(get('catalog-filters').querySelector('button')||get('back-to-filters')):
    (entry.focus.getClientRects().length?entry.focus:get('toggle-filters'));
  target.focus({preventScroll:true});
}
get('toggle-filters').onclick=()=>{
  const toggle=get('toggle-filters');
  const expanded=get('filters').classList.toggle('expanded-filters');
  if (!expanded) get('organizer-filter').open=false;
  toggle.setAttribute('aria-expanded',String(expanded));
  toggle.textContent=expanded?'Скрыть фильтры':'Ещё фильтры';
};
get('back-to-filters').onclick=event=>{
  event.preventDefault();
  controls.query.focus({preventScroll:true});
  get('filters').scrollIntoView({block:'start'});
};
function drawFilterResults(count,otherMonths) {
  const found='В подборке '+raceCount(count);
  const empty=otherMonths?'По этим фильтрам есть забеги в другие месяцы.':
    filterEmptyMessage()||'По этим фильтрам забегов нет.';
  const text=!count?empty:count===races.length?found:found+' из '+races.length;
  const status=get('filter-results');
  if (status.textContent!==text) status.textContent=text;
  get('show-results').disabled=!count&&!otherMonths;
  const noResults=!count&&!otherMonths;
  get('filter-recovery').hidden=!noResults&&!filterUndo;
  get('catalog-empty').hidden=!noResults;
  get('catalog-empty-message').textContent=empty;
  get('undo-filter').hidden=!noResults||!filterOrder.length;
  get('filter-undo-notice').hidden=!filterUndo;
  get('filter-undo-message').textContent=filterUndo?'Снят фильтр «'+filterUndo.label+'».':'';
}
get('undo-filter').onclick=()=>{
  const entry=activeFilters.get(filterOrder.at(-1));
  if (!entry) return;
  const before=captureFilters();
  entry.remove();
  filterUndo={before,label:entry.label,after:filterSignature()};
  refresh();
  get('restore-filter').focus({preventScroll:true});
};
get('restore-filter').onclick=()=>{
  if (!filterUndo) return;
  const {before}=filterUndo;
  for (const [key,value] of Object.entries(before.values)) {
    if (key==='organizer'&&value&&![...controls.organizer.options].some(option=>option.value===value)) {
      controls.organizer.append(make('option',{value},organizerLabels.get(value)));
    }
    controls[key].value=value;
  }
  quickFilters.clear();
  for (const key of before.quick) quickFilters.add(key);
  pointFilter=before.point;
  selected=before.selected;
  filterOrder=before.order;
  filterUndo=null;
  refresh();
  (get('undo-filter').hidden?get('catalog-title'):get('undo-filter')).focus({preventScroll:true});
};
function goToCatalog() {
  if (catalogMode==='map') setCatalogMode('list');
  get('catalog-title').focus({preventScroll:true});
  get('catalog').scrollIntoView({block:'start'});
}
for (const id of ['show-results','map-to-catalog']) {
  get(id).addEventListener('click',event=>{
    event.preventDefault();
    goToCatalog();
  });
}
for (const button of document.querySelectorAll('.quick-filter')) {
  button.onclick=()=>{
    const key=button.dataset.filter;
    if (quickFilters.has(key)) quickFilters.delete(key);
    else {
      if (key==='registration') quickFilters.delete('registrationUpcoming');
      if (key==='registrationUpcoming') quickFilters.delete('registration');
      quickFilters.add(key);
    }
    refresh();
  };
}
if (teamActivity!==null) {
  get('team-activity-note').hidden=true;
  for (const button of document.querySelectorAll('[data-filter^="team"]')) {
    button.removeAttribute('aria-describedby');
  }
}
function optionKey(option) {
  return ShortlistStorage.optionKey(option);
}
function activeSavedRaces() {
  if (!teamConfig||!teamReadState.hasKey||teamReadState.awaiting) return savedRaces;
  const records=new Map();
  for (const mark of teamReadState.own||[]) {
    const id=String(mark.raceId),entry=records.get(id)||{want:false,bought:new Set(),previous:[]};
    if (mark.kind==='хочу') entry.want=true;
    else entry.bought.add('distance:'+mark.distanceId);
    records.set(id,entry);
  }
  return records;
}
function boughtOptions(race) {
  const purchased=activeSavedRaces().get(stableKey(race))?.bought;
  return purchased?.size?raceOptions(race).filter(option=>purchased.has(optionKey(option))):[];
}
function wantedOptions(race) {
  const entry=activeSavedRaces().get(stableKey(race));
  return entry?.want&&entry.previous.length?raceOptions(race).filter(option=>entry.previous.includes(optionKey(option))):[];
}
function raceIsSaved(race) {return activeSavedRaces().get(stableKey(race))?.want===true||boughtOptions(race).length>0;}
function shortlistEntries() {
  const want=[], bought=[];
  for (const race of races) {
    if (activeSavedRaces().get(stableKey(race))?.want) want.push({race,option:null});
    for (const option of boughtOptions(race)) bought.push({race,option});
  }
  return {want,bought};
}
function updateTeamPreview(race) {
  if (teamActivity!==null) return;
  const button=get('race-button-'+race.id);
  if (!button) return;
  if (matchesTeamFilters(race)) {
    drawRaceTeamMark(race,button);
    drawMarkers();
    return;
  }
  const restoreFocus=button.closest('.race').contains(document.activeElement);
  const index=visible.indexOf(race);
  refresh();
  if (restoreFocus) {
    const nearby=visible[index]||visible[index-1];
    (get('race-button-'+nearby?.id)||get('catalog-title')).focus();
  }
}
function toggleSaved(race,option) {
  if (teamConfig&&teamReadState.hasKey&&!teamReadState.awaiting) return toggleTeamSaved(race,option);
  const key=stableKey(race);
  const selection=optionKey(option);
  const entry=savedRaces.get(key)||{want:false,bought:new Set(),previous:[]};
  let marked;
  if (option) {
    marked=!entry.bought.delete(selection);
    if (marked) entry.bought.add(selection);
  } else {
    entry.want=!entry.want;
    marked=entry.want;
  }
  if (entry.want||entry.bought.size) savedRaces.set(key,entry);
  else savedRaces.delete(key);
  const savedLocally=writeShortlist(savedRaces);
  if (!savedLocally&&get('team-status')) {get('team-status').textContent='Браузер не разрешил сохранить избранное. Отметки останутся только в этой вкладке.';get('team-status').hidden=false;}
  get('copy-status').textContent='';
  get('copy-fallback').hidden=true;
  drawShortlist();
  for (const button of document.querySelectorAll('[data-saved-race="'+race.id+'"]')) renderSaveButton(button,race);
  for (const shortcut of document.querySelectorAll('[data-shortlist-race="'+race.id+'"]')) shortcut.hidden=!raceIsSaved(race);
  const detail=get('race-detail-'+race.id);
  const message=(option?(marked?'Купил слот':'Отметка о покупке снята'):
    (marked?'Добавлено в «Хочу пробежать»':'Убрано из «Хочу пробежать»'))+
    (savedLocally?'':' Не удалось сохранить на устройстве: отметка останется только в этой вкладке.');
  const feedback=detail&&!detail.hidden&&[...detail.querySelectorAll('.save-distance')]
    .find(button=>button.dataset.option===selection)?.closest('tr').querySelector('.option-save-feedback');
  if (feedback) {
    for (const entry of detail.querySelectorAll('.option-save-feedback')) {
      if (entry!==feedback&&entry.textContent) entry.textContent='';
    }
    feedback.textContent=message;
  } else {
    get('save-notice').textContent=race.name+(option?' · '+optionLabel(option):'')+'. '+message;
  }
  updateTeamPreview(race);
}
function makeSaveButton(race,option=null) {
  const button=make('button',{type:'button',class:'save-button '+(option?'save-distance':'save-race'),
    'data-saved-race':race.id});
  if (option) {
    button.dataset.option=optionKey(option);
    button.setAttribute('aria-label','Купил слот · '+race.name+' · '+optionLabel(option));
  }
  const icon=svg('svg',{viewBox:'0 0 24 24','aria-hidden':'true'});
  if (option) {
    icon.append(svg('path',{d:'M5.7 6.5H21L19 15H8Z'}),
      svg('path',{d:'M2.5 4h2.5l.7 2.5',fill:'none','stroke-linecap':'round'}),
      svg('circle',{cx:9.5,cy:19.5,r:1.2,fill:'currentColor',stroke:'none'}),
      svg('circle',{cx:18,cy:19.5,r:1.2,fill:'currentColor',stroke:'none'}));
  } else {
    icon.append(svg('path',{d:'M12 20.5l-1.1-1C6.7 15.8 4 13.3 4 9.9a4.4 4.4 0 0 1 8-2.6 4.4 4.4 0 0 1 8 2.6c0 3.4-2.7 5.9-6.9 9.6z'}));
  }
  button.append(icon);
  renderSaveButton(button,race);
  button.onclick=()=>toggleSaved(race,option);
  return button;
}
function renderSaveButton(button,race) {
  const option=button.dataset.option;
  const record=activeSavedRaces().get(stableKey(race));
  const saved=option===undefined?record?.want===true:!!record?.bought.has(option);
  button.classList.toggle('is-saved',saved);
  if (option===undefined) button.setAttribute('aria-label','Хочу пробежать · '+race.name);
  button.title=option===undefined?(saved?'Убрать из «Хочу пробежать»':'Хочу пробежать'):
    (saved?'Снять отметку о покупке':'Купил слот');
  button.setAttribute('aria-pressed',String(saved));
  if (teamConfig&&teamReadState.hasKey) renderTeamSaveButton(button,race);
}
function savedDate(race,option) {
  return slotSchedule(option||{})||dateText(race);
}
function drawShortlistGroup(group,list) {
  const container=get('saved-'+group);
  get('empty-'+group).hidden=!!list.length;
  container.replaceChildren(...list.map(({race,option},index)=>{
    const item=make('li');
    const text=make('div',{class:'saved-info'});
    const distance=option?optionLabel(option):'';
    const metadata=[distance,savedDate(race,option),option?.place||race.place].filter(Boolean).join(' · ');
    text.append(race.site?link(race.site,race.name):make('strong',{},race.name),
      make('span',{class:'saved-when'},metadata));
    const previous=option?[]:wantedOptions(race);
    if (previous.length) text.append(make('span',{class:'saved-when'},
      'Ранее сохранённые дистанции · '+previous.map(optionLabel).join(', ')));
    const facts=make('div',{class:'saved-facts'});
    const status=registrationPresentation(race);
    if (option?.price!==undefined) facts.append(priceElement(option));
    if (option?.ascent!==undefined) facts.append(make('span',{},'Набор '+ascentLabel(option)));
    facts.append(make('span',{class:('source-state '+status.className).trim()},status.label));
    text.append(facts);
    const actions=make('div',{class:'saved-row-actions'});
    const download=make('button',{type:'button',class:'plain-button saved-calendar',
      'aria-label':['В календарь',race.name,distance].filter(Boolean).join(' · ')},'В календарь');
    download.onclick=()=>downloadCalendar(race,option||(previous.length===1?previous[0]:null));
    const remove=make('button',{type:'button',class:'plain-button saved-remove',
      'aria-label':[option?'Снять отметку о покупке':'Убрать из «Хочу пробежать»',race.name,distance].filter(Boolean).join(' · ')});
    remove.append(crossIcon());
    remove.onclick=()=>{
      toggleSaved(race,option);
      const buttons=container.querySelectorAll('.saved-remove');
      (buttons[Math.min(index,buttons.length-1)]||get('open-shortlist')).focus({preventScroll:true});
    };
    actions.append(download,remove);
    item.append(text,actions);
    return item;
  }));
}
function drawShortlist() {
  const {want,bought}=shortlistEntries();
  const count=new Set([...want,...bought].map(({race})=>race.id)).size;
  get('saved-count').textContent=count?String(count):'';
  get('copy-shortlist').disabled=!count;
  get('download-shortlist').disabled=!count;
  drawShortlistGroup('want',want);
  drawShortlistGroup('bought',bought);
}
function openShortlist(raceId=null) {
  shortlistOrigin=raceId;
  get('shortlist-panel').hidden=false;
  get('open-shortlist').setAttribute('aria-expanded','true');
  drawShortlist();
  if (raceId!==null) {
    get('open-shortlist').focus({preventScroll:true});
    get('shortlist').scrollIntoView({block:'start'});
  }
}
function closeShortlist() {
  get('shortlist-panel').hidden=true;
  get('open-shortlist').setAttribute('aria-expanded','false');
  const trigger=shortlistOrigin===null?null:
    get('race-detail-'+shortlistOrigin)?.querySelector('.saved-shortcut');
  const raceButton=shortlistOrigin===null?null:get('race-button-'+shortlistOrigin);
  const target=trigger&&!trigger.hidden&&!trigger.closest('[hidden]')?trigger:raceButton||get('open-shortlist');
  shortlistOrigin=null;
  target.focus();
}
get('open-shortlist').onclick=()=>{
  if (get('shortlist-panel').hidden) openShortlist();
  else closeShortlist();
};
get('close-shortlist').onclick=closeShortlist;
get('download-shortlist').onclick=()=>{
  const {want,bought}=shortlistEntries();
  const boughtRaces=new Set(bought.map(({race})=>race.id));
  const list=[...want.filter(({race})=>!boughtRaces.has(race.id)).flatMap(({race,option})=>{
    const previous=wantedOptions(race);
    return previous.length?previous.map(course=>({race,option:course})):[{race,option}];
  }),...bought].sort((a,b)=>a.race.start.localeCompare(b.race.start));
  if (list.length) downloadCalendarFile(calendarDocument(list.map(({race,option})=>calendarEvent(race,option))),
    'zabegi-rossii-2027-izbrannoe.ics');
};
function shortlistText() {
  const {want,bought}=shortlistEntries();
  const groups=[['Хочу пробежать',want],['Купил слот',bought]].filter(([,items])=>items.length);
  const sections=groups.map(([title,items])=>[title,...items.map(({race,option})=>[
    race.name+(option?' · '+optionLabel(option):'')+' · '+savedDate(race,option),race.place,race.site
  ].filter(Boolean).join('\n'))].join('\n\n'));
  return sections.length?'Забеги России 2027 — Избранное\n\n'+sections.join('\n\n'):'';
}
get('copy-shortlist').onclick=async()=>{
  const text=shortlistText();
  if (!text) return;
  const status=get('copy-status');
  try {
    await navigator.clipboard.writeText(text);
    get('copy-fallback').hidden=true;
    status.textContent='Список скопирован.';
  } catch {
    const textarea=get('shortlist-text');
    get('copy-fallback').hidden=false;
    textarea.value=text;
    textarea.focus();
    textarea.select();
    status.textContent='Браузер не дал доступ к буферу обмена. Текст выделен и готов к копированию.';
  }
};
function slotSchedule(option) {
  if (!option.date&&!option.time) return '';
  const date=option.date ? (option.end&&option.end!==option.date
    ? dateText({start:option.date,end:option.end}) : dateLabel(option.date)) : '';
  return [date,option.time].filter(Boolean).join(', ');
}
function optionName(option) {return option.name||distanceLabel(option.km);}
function optionLabel(option) {
  const name=optionName(option);
  if (option.nominalKm===undefined||option.nominalKm===option.km) return name;
  return option.name
    ? name+' · '+distanceLabel(option.km)
    : name+' (при регистрации '+distanceLabel(option.nominalKm)+')';
}
function raceOptions(race) {
  return race.detail?.slots||[];
}
function showPrice(price) {return price===0?'Бесплатно':nf.format(price)+' ₽';}
function priceValidity(option,now=registrationNow) {
  const until=option?.priceUntil;
  const today=new Date(now.valueOf()+3*60*60000).toISOString().slice(0,10);
  const expired=option?.price!==undefined&&Boolean(until)&&today>until;
  return {until,expired,warning:expired?'Цена могла измениться, проверьте у организатора':''};
}
function priceElement(option) {
  const wrapper=make('span',{class:'price-value'},showPrice(option.price));
  const status=priceValidity(option);
  if (status.until) {
    const label='По '+dateLabel(status.until,true)+' включительно';
    const until=option.priceSource?link(option.priceSource,label):make('span',{},label);
    until.className='price-validity';
    if (option.priceSource) until.setAttribute('aria-label',label+' — источник срока цены');
    wrapper.append(until);
  }
  if (status.warning) wrapper.append(make('span',{class:'price-validity price-warning'},status.warning));
  return wrapper;
}
function fieldFreshness(race,now=registrationNow) {
  if (!race.fieldChecks) return [];
  const today=new Date(now.valueOf()+3*60*60000).toISOString().slice(0,10);
  const day=value=>Date.parse(value+'T00:00:00Z')/86400000;
  const threshold=day(race.start)-day(today)<=30?7:14;
  const slots=raceOptions(race), lines=[];
  for (const field of ['price','start']) {
    const eligible=field==='price'?slots.filter(s=>s.price!==undefined&&!priceValidity(s,now).expired):
      slots.filter(s=>Boolean(s.time));
    // Expired tariffs already carry a warning beside their price. Summarise
    // only the other prices; do not repeat that warning for the whole card.
    if (field==='price'&&!eligible.length&&slots.some(s=>priceValidity(s,now).expired)) continue;
    const noun=field==='price'?(slots.some(s=>priceValidity(s,now).expired)?'Остальные цены':'Цены'):'Время старта';
    const checks=eligible.map(s=>race.fieldChecks[field][s.id]);
    const covered=eligible.length>0&&checks.every(c=>c&&/^\d{4}-\d{2}-\d{2}$/.test(c.on)&&
      Number.isFinite(day(c.on))&&day(c.on)<=day(today));
    const on=covered?checks.map(c=>c.on).sort()[0]:null;
    const age=on?day(today)-day(on):null;
    const fresh=covered&&age<=threshold&&checks.every(c=>!c.uncertain);
    let text;
    if (fresh&&field==='start'&&checks.every(c=>c.regulation)) {
      text='Время старта — по положению, проверено '+dateLabel(on);
    } else if (fresh) {
      const relative=age===0?'сегодня':age===1?'вчера':age+' '+
        (age%10===1&&age%100!==11?'день':age%10>=2&&age%10<=4&&!(age%100>=12&&age%100<=14)?'дня':'дней')+' назад';
      text=(field==='price'?noun+' проверены ':'Время старта проверено ')+relative;
    } else {
      text=noun+(on?' — по данным на '+dateLabel(on)+', уточните у организатора':' — уточните у организатора');
    }
    lines.push({field,text,on,fresh});
  }
  return lines;
}
function fieldFreshnessElement(race) {
  const lines=fieldFreshness(race);
  if (!lines.length) return null;
  const summary=make('div',{class:'field-freshness','aria-label':'Проверка цен и времени старта'});
  for (const line of lines) summary.append(make('p',{'data-field-check':line.field},line.text));
  return summary;
}
function ascentLabel(option) {
  return option?.ascent===undefined?'':(option.ascentLowerBound?'≥ ':'+')+nf.format(option.ascent)+' м';
}
function courseDetails(race,slots) {
  const columns=[
    ['Взнос',option=>option.price===undefined?'':showPrice(option.price)],
    ['Старт',slotSchedule],
    ['Набор высоты',ascentLabel],
    ['Лимит',option=>option.limit===undefined?'':minutesLabel(option.limit)]
  ].filter(([,format])=>slots.some(option=>format(option)));
  if (!slots.length) return null;
  const caption=columns.length?'Дистанции и условия':'Дистанции';
  const wrapper=make('div',{class:'course-details',tabindex:0,'aria-label':caption});
  const table=make('table',{role:'table'});
  const filtered=distanceIsFiltered();
  const matches=option=>matchesSelectedCourse(race,option);
  const canCollapse=filtered&&slots.some(matches)&&slots.some(option=>!matches(option));
  const header=make('thead',{role:'rowgroup'}), heading=make('tr',{role:'row'}), body=make('tbody',{role:'rowgroup'});
  const otherId='course-remaining-'+race.id;
  const other=canCollapse?make('tbody',{role:'rowgroup',id:otherId,hidden:''}):null;
  const favorite=make('th',{scope:'col',role:'columnheader',class:'course-favorite'});
  favorite.textContent='Купил слот';
  heading.append(favorite,make('th',{scope:'col',role:'columnheader'},'Дистанция'),
    ...columns.map(([title])=>make('th',{scope:'col',role:'columnheader'},title)),
    make('th',{scope:'col',role:'columnheader'},'Календарь'));
  header.append(heading);
  for (const option of slots) {
    const match=filtered&&matches(option);
    const row=make('tr',{role:'row',class:match?'course-match':''});
    const favorite=make('td',{role:'cell',class:'course-favorite'});
    favorite.append(make('span',{class:'course-favorite-label','aria-hidden':'true'},'Купил слот'),makeSaveButton(race,option));
    const name=make('th',{scope:'row',role:'rowheader'},optionLabel(option));
    if (match) name.prepend(make('span',{class:'sr-only'},'По фильтру: '));
    if (option.audience==='kids') name.append(make('span',{class:'course-audience'},'Детская дистанция'));
    if (distanceHasSupportPoint(race,option)) name.append(supportBadge('course-support-point'));
    name.append(make('span',{class:'option-save-feedback',role:'status'}));
    const buyers=teamDistanceSummary(race,option);
    if (buyers) name.append(buyers);
    row.append(favorite,name);
    for (const [title,format] of columns) {
      const value=format(option);
      const cell=make('td',{role:'cell',class:'course-metric'+(value?'':' is-empty')});
      if (value) cell.append(make('span',{class:'course-metric-label','aria-hidden':'true'},title));
      cell.append(title==='Взнос'&&option.price!==undefined?priceElement(option):(value||'—'));
      row.append(cell);
    }
    const calendar=make('td',{role:'cell',class:'course-calendar'});
    calendar.append(calendarButton(race,option));
    row.append(calendar);
    (other&&!match?other:body).append(row);
  }
  table.append(make('caption',{},caption),header,body);
  if (other) {
    const toggle=make('button',{type:'button',class:'plain-button course-disclosure',
      'aria-expanded':'false','aria-controls':otherId},'Все дистанции');
    toggle.onclick=()=>{
      other.hidden=!other.hidden;
      toggle.setAttribute('aria-expanded',String(!other.hidden));
      toggle.textContent=other.hidden?'Все дистанции':'Свернуть остальные дистанции';
    };
    wrapper.append(toggle);
    table.append(other);
  }
  wrapper.append(table);
  return wrapper;
}
function logistics(info,site) {
  const items=[['Трасса',info.terrain],['Точка старта',info.startPoint],['Выдача номера',info.bib],
    ['Как добраться',info.transfer],['Допуск и экипировка',info.gear]].filter(([,value])=>value);
  const profile=info.profile!==site&&info.profile;
  if (!items.length&&!profile) return null;
  const section=make('section',{class:'logistics'});
  const content=make('dl');
  for (const [label,value] of items) content.append(make('dt',{},label),make('dd',{},value));
  if (profile) {
    const reference=make('dd');
    reference.append(link(profile,'Открыть профиль или трек'));
    content.append(make('dt',{},'Маршрут'),reference);
  }
  section.append(make('h3',{},'Трасса и поездка'),content);
  return section;
}
function racePlanning(race,slots) {
  const info=race.detail||{};
  const wrapper=make('div',{class:'race-planning'});
  const team=teamRaceSummary(race);
  if (team) wrapper.append(team);
  const registration=make('div',{class:'reg-summary'});
  const {state,className,label,scheduleNote,reminderDate,check}=registrationPresentation(race);
  const checked=check?make('span',{class:'registration-date'},'Проверено '):null;
  if (checked) {
    checked.append(make('time',{datetime:check.on},dateLabel(check.on,true)));
  }
  registration.append(make('h3',{class:className},label));
  if (scheduleNote) registration.append(make('span',{class:'as-of'},scheduleNote));
  if (info.deadline&&state!=='closed') {
    const timeZone=raceUtcOffsets[race.region]==='+03:00'?'мск':'по местному времени';
    const deadline='Приём заявок до '+dateLabel(info.deadline)+(info.deadlineTime?', '+info.deadlineTime+' '+timeZone:'');
    registration.append(make('span',{class:'as-of'},deadline));
  }
  wrapper.append(registration);
  const sourceLabels={review:'Уточните у организатора: изменения ещё проверяются.',conflict:'Уточните у организатора: первоисточники расходятся.',aggregator:'По данным агрегатора.',missing:'Нет в источнике, уточните у организатора.'};
  const sourceNotes=Object.values(info.autopilotNotes||{});
  if (info.cancelled===true) wrapper.append(make('p',{class:'subtle'},'Старт отменён организатором.'));
  for (const kind of [...new Set(sourceNotes.map(note=>note.kind))]) {
    if (sourceLabels[kind]) wrapper.append(make('p',{class:'subtle'},sourceLabels[kind]));
  }
  if (raceHasSupportPoint(race)) wrapper.append(supportBadge('course-support-point','Наша точка поддержки для всего забега'));
  const support=supportDetails(race);
  if (support) wrapper.append(support);
  if (info.registrationNote) wrapper.append(make('p',{class:'subtle'},info.registrationNote));
  const actions=make('div',{class:'race-actions'});
  if (info.regUrl&&info.cancelled!==true&&(state==='open'||info.regUrl!==race.site)) {
    const registration=link(info.regUrl,state==='open'?'Зарегистрироваться':'Страница регистрации');
    registration.className='cta';
    const primary=make('div',{class:'registration-action'});
    primary.append(registration);
    if (checked) primary.append(checked);
    actions.append(primary);
  } else if (checked) registration.append(checked);
  if (reminderDate) {
    const reminder=make('button',{type:'button',class:'plain-button registration-reminder'},'Напомнить в календаре');
    reminder.onclick=()=>downloadCalendarFile(registrationCalendarFile(race,reminderDate),'registraciya-'+reminderDate+'-'+race.id+'.ics');
    actions.append(reminder);
  }
  const shortlistLink=make('button',{type:'button',class:'plain-button saved-shortcut','data-shortlist-race':race.id},'Открыть избранное');
  shortlistLink.hidden=!raceIsSaved(race);
  shortlistLink.onclick=()=>openShortlist(race.id);
  actions.append(shortlistLink);
  wrapper.append(actions);
  const table=courseDetails(race,slots);
  const freshness=fieldFreshnessElement(race);
  if (freshness) wrapper.append(freshness);
  wrapper.append(table||calendarControls(race));
  const trip=logistics(info,race.site);
  if (trip) wrapper.append(trip);
  const links=make('div',{class:'links'});
  const terrainSource=info.trailTerrain?.source;
  for (const url of new Set([race.source,info.regulationUrl,info.dataUrl,terrainSource].filter(Boolean))) {
    const regulation=url===info.regulationUrl||/\.pdf$|polozh|regulation|reglament|\/rules|\/conditions|\/statement/i.test(new URL(url).pathname);
    if (regulation) links.append(link(url,url===info.regulationUrl&&info.regulationDraft?'Проект положения':'Положение'));
    else if (![race.site,info.regUrl,info.profile].includes(url)) links.append(link(url,
      url===info.dataUrl?'Дистанции и условия':url===terrainSource?'Описание трассы':race.status==='D'?'Страница организатора':statuses[race.status]));
  }
  if (links.childElementCount) wrapper.append(links);
  return wrapper;
}


function icsEscape(value) {
  return String(value).replaceAll('\\','\\\\').replace(/\r\n|\r|\n/g,'\\n')
    .replaceAll(';','\\;').replaceAll(',','\\,');
}
function foldCalendarLine(line) {
  const parts=[];
  let segment='', size=0;
  for (const letter of line) {
    const bytes=utf8.encode(letter).length;
    if (size+bytes>75) {
      parts.push(segment);
      segment=' ';
      size=1;
    }
    segment+=letter;
    size+=bytes;
  }
  parts.push(segment);
  return parts.join('\r\n');
}
function calendarIdentifier(race,option,event='event') {
  let hash=2166136261;
  const key=(calendarRaceKeys.get(race.id)||stableKey(race))+'|'+(option?optionName(option):event);
  for (const byte of utf8.encode(key)) hash=Math.imul(hash^byte,16777619);
  return (hash>>>0).toString(16)+'@russia-races-2027';
}
function calendarUtc(date) {
  return date.toISOString().slice(0,19).replace(/[:-]/g,'')+'Z';
}
function allDayCalendarDates(first,last) {
  const next=civilDate(last);
  next.setUTCDate(next.getUTCDate()+1);
  const compact=date=>date.replaceAll('-','');
  return ['DTSTART;VALUE=DATE:'+compact(first),'DTEND;VALUE=DATE:'+compact(next.toISOString().slice(0,10))];
}
function calendarDates(race,option) {
  const first=option?.date||race.start;
  const last=option?.date?(option.end||option.date):race.end;
  const offset=raceUtcOffsets[option?.region||race.region];
  if (option?.time&&offset&&first===last) {
    const time=new Date(first+'T'+option.time+':00'+offset);
    if (Number.isFinite(time.valueOf())) {
      const end=new Date(time.valueOf()+(option.limit||120)*60000);
      return ['DTSTART:'+calendarUtc(time),'DTEND:'+calendarUtc(end)];
    }
  }
  return allDayCalendarDates(first,last);
}
function calendarEvent(race,option) {
  const dates=calendarDates(race,option);
  const title=race.name+(option?' · '+optionLabel(option):'');
  const notes=[
    race.detail?.startPoint&&!option?.place ? 'Старт: '+race.detail.startPoint : '',
    dates[0].startsWith('DTSTART:')&&!option.limit?'Для календаря отведено 2 часа.':'',
    race.site?'Сайт: '+race.site:''
  ].filter(Boolean).join('\n');
  return [
    'BEGIN:VEVENT','UID:'+calendarIdentifier(race,option),'DTSTAMP:'+calendarUtc(new Date()),
    ...dates,
    'SUMMARY:'+icsEscape(title),'LOCATION:'+icsEscape(option?.place||race.place),'DESCRIPTION:'+icsEscape(notes),
    ...(race.site?['URL:'+race.site]:[]),'END:VEVENT'
  ];
}
function calendarDocument(events) {
  const lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Zabegi Rossii//Calendar 2027//RU','CALSCALE:GREGORIAN',
    ...events.flat(),'END:VCALENDAR'];
  return lines.map(foldCalendarLine).join('\r\n')+'\r\n';
}
function calendarFile(race,option) {return calendarDocument([calendarEvent(race,option)]);}
function registrationCalendarFile(race,date) {
  const title=icsEscape('Открытие регистрации · '+race.name);
  const url=race.detail?.regUrl||race.site;
  return calendarDocument([[
    'BEGIN:VEVENT','UID:'+calendarIdentifier(race,null,'registration'),'DTSTAMP:'+calendarUtc(new Date()),
    ...allDayCalendarDates(date,date),'SUMMARY:'+title,...(url?['URL:'+url]:[]),
    'TRANSP:TRANSPARENT','BEGIN:VALARM','ACTION:DISPLAY','TRIGGER:PT9H','DESCRIPTION:'+title,'END:VALARM','END:VEVENT'
  ]]);
}
function downloadCalendar(race,option) {
  downloadCalendarFile(calendarFile(race,option),'zabeg-'+race.start+'-'+race.id+'.ics');
}
function downloadCalendarFile(file,filename) {
  const content=new Blob([file],{type:'text/calendar;charset=utf-8'});
  const url=URL.createObjectURL(content);
  const anchor=make('a',{href:url,download:filename,hidden:''});
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}
function calendarButton(race,option) {
  const label='Добавить в\u00a0календарь';
  const button=make('button',{type:'button',class:'plain-button race-calendar',
    'aria-label':option?label+' · '+optionLabel(option):label},label);
  button.onclick=()=>downloadCalendar(race,option);
  return button;
}
function calendarControls(race) {
  const line=make('div',{class:'calendar-controls'});
  line.append(make('strong',{},'Сохранить себе в календарь'),calendarButton(race,null));
  return line;
}
