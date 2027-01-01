const registrationStates={open:'Регистрация открыта',soldout:'Лимит исчерпан',closed:'Регистрация закрыта',planned:'Регистрация ожидается',unknown:'Статус регистрации уточняется'};
const quickFilters=new Set();
let activeFilters=new Map();
let filterOrder=[];
const quickLabels={mine:'Мои забеги',registration:'Регистрация открыта',
  supportPoint:'Точка поддержки',mayor:'Есть мэр',noMayor:'Мэра ещё нет',teamWant:'Хотят наши атлеты',teamRun:'Бегут наши атлеты',majors:'Мировые мейджоры'};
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
// Зарубежный старт несёт свой часовой пояс; у российских он берётся по региону.
function raceOffset(race,region) {
  return region?raceUtcOffsets[region]:race.detail?.utcOffset||raceUtcOffsets[race.region];
}
let registrationNow=new Date();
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
    // Регистрация уже идёт или закрыта: прошедшая дата её открытия ничего не добавляет.
    if (info.state!=='planned') return info.opensOn>reference?'Старт регистрации '+date:'';
    return (hasUpcomingRegistration(info,reference)?'Регистрация откроется ':'Открытие планировалось ')+date;
  }
  if (info.opensMonth) {
    const [year,month]=info.opensMonth.split('-').map(Number);
    const locative=['январе','феврале','марте','апреле','мае','июне','июле','августе','сентябре','октябре','ноябре','декабре'][month-1];
    if (info.state!=='planned') return info.opensMonth>reference.slice(0,7)?'Старт регистрации в '+locative+' '+year:'';
    return (hasUpcomingRegistration(info,reference)?'Регистрация в ':'Открытие планировалось в ')+locative+' '+year;
  }
  return '';
}
function registrationPresentation(race,now=registrationNow) {
  const info=race.detail||{};
  if (info.cancelled===true) return {state:'closed',upcoming:false,className:'',label:'Старт отменён',scheduleNote:'Отмена опубликована организатором',reminderDate:'',check:null};
  const offset=raceOffset(race)||'+03:00';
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
function quickMatches(race) {
  if (quickFilters.has('registration')&&registrationPresentation(race).state!=='open') return false;
  if (quickFilters.has('mine')&&!raceIsSaved(race)) return false;
  if (quickFilters.has('supportPoint')&&!supportPointMatches(race)) return false;
  if (quickFilters.has('majors')&&!race.major) return false;
  if (quickFilters.has('mayor')&&!race.mayor) return false;
  if (quickFilters.has('noMayor')&&race.mayor) return false;
  return matchesTeamFilters(race);
}
// «Тип забега»: покрытие из каталога или формат — бэкъярд и эстафета бывают на любом покрытии.
function matchesKind(race,value) {
  if (value==='backyard') return isBackyard(race);
  if (value==='relay') return isRelay(race);
  return !value||race.kind===value;
}
function isRelay(race) {
  const text=[race.name,...raceOptions(race).map(option=>[option.name,option.label].filter(Boolean).join(' '))].join(' ');
  return /эстафет|relay/i.test(text);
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
    if (!teamReadState.snapshot) return teamReadState.phase==='unavailable'?'Общие отметки временно недоступны.':'Загружаем общие отметки…';
    return 'В этой выборке нет общих отметок команды.';
  }
  if (teamConfig&&quickFilters.has('mine')&&teamReadState.hasKey&&!teamReadState.me) return teamReadState.phase==='unavailable'?
    'Не удалось загрузить ваши отметки. Скоро попробуем ещё раз.':'Загружаем ваши отметки…';
  if (teamActivity===null) {
    const want=quickFilters.has('teamWant'), run=quickFilters.has('teamRun');
    if (want&&run) return 'В этой выборке нет ваших отметок.';
    if (want) return 'В этой выборке нет ваших отметок «Хочу пробежать».';
    if (run) return 'В этой выборке нет ваших отметок «Купил слот».';
  }
  if (!pastPeriod&&controls.month.value&&!catalogRaces.some(race=>inMonth(race,Number(controls.month.value)))) {
    return 'Старты в этом месяце ещё собираем.';
  }
  return quickFilters.has('supportPoint')?supportPointEmptyMessage():'';
}
function updateRegistrationClock() {
  const next=new Date();
  const periodChanged=publishedRaces.some(race=>raceIsPast(race,registrationNow)!==raceIsPast(race,next));
  const changed=periodChanged||catalogRaces.some(race=>{
    const before=registrationPresentation(race), after=registrationPresentation(race,next);
    return before.state!==after.state||before.label!==after.label||before.scheduleNote!==after.scheduleNote||raceOptions(race).some(option=>
      priceValidity(option).expired!==priceValidity(option,next).expired)||
      (race.fieldChecks&&new Date(registrationNow.valueOf()+3*60*60000).toISOString().slice(0,10)!==
        new Date(next.valueOf()+3*60*60000).toISOString().slice(0,10));
  });
  registrationNow=next;
  if (changed) {
    refresh();
  }
}
function matchesTeamFilters(race) {
  const wants=quickFilters.has('teamWant'), runs=quickFilters.has('teamRun');
  if (!wants&&!runs) return true;
  const {want,run}=teamMarks(race);
  // Купивший слот тоже хочет бежать: «Хотят» включает покупки. «Бегут» сужает до покупок, в том числе вместе с «Хотят».
  return run>0||(!runs&&want>0);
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
    if (!control.value||(pastPeriod&&key==='month')) continue;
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
  for (const id of ['catalog-filters']) {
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
function drawFilterResults(count,otherMonths,total=races.length) {
  const found='В подборке '+raceCount(count);
  const empty=otherMonths?'По этим фильтрам есть забеги в другие месяцы.':
    filterEmptyMessage()||'По этим фильтрам забегов нет.';
  const text=Typography.text(!count?empty:count===total?found:found+' из '+total);
  const status=get('filter-results');
  if (status.textContent!==text) status.textContent=text;
  const noResults=!count&&!otherMonths;
  get('filter-recovery').hidden=!noResults&&!filterUndo;
  get('catalog-empty').hidden=!noResults;
  get('catalog-empty-message').textContent=Typography.text(empty);
  get('undo-filter').hidden=!noResults||!filterOrder.length;
  get('filter-undo-notice').hidden=!filterUndo;
  get('filter-undo-message').textContent=filterUndo?Typography.text('Снят фильтр «'+filterUndo.label+'».'):'';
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
for (const button of document.querySelectorAll('.quick-filter')) {
  button.onclick=()=>{
    const key=button.dataset.filter;
    if (quickFilters.has(key)) quickFilters.delete(key);
    else {
      // «Есть мэр» и «Мэра ещё нет» исключают друг друга: нажатие одного снимает другой.
      if (key==='mayor') quickFilters.delete('noMayor');
      if (key==='noMayor') quickFilters.delete('mayor');
      quickFilters.add(key);
      if (key==='mine'&&pastPeriod) {
        const month=savedArchiveMonth();
        if (month) return selectCalendarMonth(month);
      }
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
function updateTeamPreview(race) {
  if (teamActivity!==null&&!quickFilters.has('mine')) return;
  const button=get('race-button-'+race.id);
  if (!button) return;
  if (quickMatches(race)) {
    if (teamActivity===null) {drawRaceTeamMark(race,button);drawMarkers();}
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
  for (const button of document.querySelectorAll('[data-saved-race="'+race.id+'"]')) renderSaveButton(button,race);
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
    feedback.textContent=Typography.text(message);
  } else {
    get('save-notice').textContent=race.name+(option?' · '+optionLabel(option):'')+'. '+message;
  }
  updateTeamPreview(race);
}
function makeSaveButton(race,option=null) {
  const button=make('button',{type:'button',class:option?'plain-button save-distance':'save-button save-race',
    'data-saved-race':race.id});
  if (option) {
    button.dataset.option=optionKey(option);
    button.setAttribute('aria-label','Купил слот · '+race.name+' · '+optionLabel(option));
  }
  if (option) button.append(make('span',{'aria-hidden':'true'},'Купил слот'));
  else {
    const icon=svg('svg',{viewBox:'0 0 24 24','aria-hidden':'true'});
    icon.append(svg('path',{d:'M12 20.5l-1.1-1C6.7 15.8 4 13.3 4 9.9a4.4 4.4 0 0 1 8-2.6 4.4 4.4 0 0 1 8 2.6c0 3.4-2.7 5.9-6.9 9.6z'}));
    button.append(icon);
  }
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
function slotSchedule(option) {
  if (!option.date&&!option.time) return '';
  const date=option.date ? (option.end&&option.end!==option.date
    ? dateText({start:option.date,end:option.end}) : dateLabel(option.date)) : '';
  return [date,option.time].filter(Boolean).join(', ');
}
// optionName — ключ календарных событий, его не меняем; label — очищенное название для показа.
function optionName(option) {return option.name||distanceLabel(option.km);}
// Возраст допуска — отдельной строкой под дистанцией: «с 16 лет», «до 12 лет», «13–15 лет».
function optionAge(option) {
  const low=option.minAge, high=option.maxAge;
  if (high!==undefined) return low?low+'–'+high+' лет':'до '+high+' лет';
  return low===undefined?'':'с '+low+' лет';
}
function optionLabel(option) {
  if (option.label) return option.nominalKm===undefined||option.nominalKm===option.km?option.label:option.label+' · '+distanceLabel(option.km);
  const name=optionName(option);
  if (option.nominalKm===undefined||option.nominalKm===option.km) return name;
  return option.name
    ? name+' · '+distanceLabel(option.km)
    : name+' (при регистрации '+distanceLabel(option.nominalKm)+')';
}
function raceOptions(race) {
  return race.detail?.slots||[];
}
// Цены зарубежных стартов — в валюте забега: «95 €», «255 $».
function showPrice(price,currency='RUB') {
  if (price===0) return 'Бесплатно';
  if (currency==='RUB') return nf.format(price)+' ₽';
  return new Intl.NumberFormat('ru-RU',{style:'currency',currency,minimumFractionDigits:0,maximumFractionDigits:2}).format(price);
}
function priceValidity(option,now=registrationNow) {
  const until=option?.priceUntil;
  const today=new Date(now.valueOf()+3*60*60000).toISOString().slice(0,10);
  const expired=option?.price!==undefined&&Boolean(until)&&today>until;
  return {until,expired,warning:expired?'Цена могла измениться, проверьте у организатора':''};
}
// Показываем только текущую цену: срок ступени и будущие повышения не отслеживаются (решение 14.12.2026).
// Если в данных остался истёкший срок, предупреждаем, что цена могла измениться.
function priceElement(option) {
  const wrapper=make('span',{class:'price-value'},showPrice(option.price,option.currency));
  // Рубли у иностранной цены — справочно, по курсу ЦБ на день сборки (дата — над таблицей).
  if (option.priceRub!==undefined) wrapper.append(make('span',{class:'price-rub'},'≈ '+nf.format(option.priceRub)+' ₽'));
  const status=priceValidity(option);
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
// Порядок дистанций в карточке: взрослые по возрастанию, затем парные и прочие варианты, затем детские.
function courseGroup(option) {
  if (option.audience==='kids') return 2;
  return /парн|эстафет|команд|relay|team|дуэт|duo|скандинав|ходьб|каникросс|с собак/i.test(option.name||'')?1:0;
}
// Детская дистанция подписана текстом: «500 м · дети». Общие слова «Детский забег ·», «(детский)» и деление
// на мальчиков и девочек не повторяем. Собственные названия («Детская миля», «Детский трейл») остаются как есть.
function kidsCourseLabel(option) {
  const label=optionLabel(option).replace(/^детски[йе](\s+(забеги?|старты?))?(\s*·\s*|$)/i,'').replace(/\s*\(детский\)/i,'')
    .replace(/,?\s*(мальчики|девочки)$/i,'')||distanceLabel(option.km);
  return /детск|дети/i.test(label)?label:label+' · дети';
}
function orderedCourses(slots) {
  return slots.map((option,index)=>({option,index})).sort((a,b)=>courseGroup(a.option)-courseGroup(b.option)||
    (a.option.km??Infinity)-(b.option.km??Infinity)||a.index-b.index).map(({option})=>option);
}
function courseDetails(race,slots) {
  if (!slots.length) return null;
  slots=orderedCourses(slots);
  const metrics=[
    ['Взнос',option=>option.price===undefined?'':showPrice(option.price,option.currency)],
    ['Старт',slotSchedule],
    ['Набор высоты',option=>option.ascent===undefined?'':'Набор '+ascentLabel(option)],
    ['Лимит',option=>option.limit===undefined?'':'Лимит '+minutesLabel(option.limit)]
  ];
  const wrapper=make('div',{class:'course-details','aria-label':'Дистанции'});
  const table=make('table',{role:'table','aria-label':'Дистанции'});
  const filtered=distanceIsFiltered();
  const matches=option=>matchesSelectedCourse(race,option);
  const canCollapse=filtered&&slots.some(matches)&&slots.some(option=>!matches(option));
  const body=make('tbody',{role:'rowgroup'});
  const otherId='course-remaining-'+race.id;
  const other=canCollapse?make('tbody',{role:'rowgroup',id:otherId,hidden:''}):null;
  // Одинаковые строки (детские 500 м для мальчиков и для девочек) показываем одной.
  // Если отметка «Купил слот» стоит на повторе — строку оставляем, чтобы отметка не пропала.
  const seen=new Set(),bought=new Set(boughtOptions(race).map(optionKey));
  slots=slots.filter(option=>{
    const key=[option.audience==='kids'?kidsCourseLabel(option):optionLabel(option),option.price,option.currency,
      slotSchedule(option),option.ascent,option.limit].join('|');
    if (seen.has(key)&&!bought.has(optionKey(option))) return false;
    seen.add(key);
    return true;
  });
  for (const option of slots) {
    const match=filtered&&matches(option);
    const group=other&&!match?other:body;
    const row=make('tr',{role:'row',class:match?'course-match':''});
    const label=option.audience==='kids'?kidsCourseLabel(option):optionLabel(option);
    const name=make('th',{scope:'row',role:'rowheader'},label);
    if (match) name.prepend(make('span',{class:'sr-only'},'По фильтру: '));
    if (optionAge(option)) name.append(make('span',{class:'course-age'},optionAge(option)));
    if (distanceHasSupportPoint(race,option)) name.append(supportBadge('course-support-point'));
    name.append(make('span',{class:'option-save-feedback',role:'status'}));
    row.append(name);
    for (const [title,format] of metrics) {
      const value=format(option);
      const cell=make('td',{role:'cell',class:'course-metric'+(value?'':' is-empty')});
      if (value) cell.append(title==='Взнос'?priceElement(option):value);
      else cell.append(make('span',{class:'sr-only'},title+': нет данных'));
      row.append(cell);
    }
    const actions=make('td',{role:'cell',class:'course-actions'});
    actions.append(calendarButton(race,option),makeSaveButton(race,option));
    row.append(actions);
    group.append(row);
  }
  table.append(body);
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
  // Пояснение к рублям — мелко под таблицей, чтобы не отвлекало от цен.
  if (race.detail?.fxOn&&slots.some(option=>option.priceRub!==undefined)) {
    wrapper.append(make('p',{class:'price-fx'},'Цены в рублях — справочно, по курсу ЦБ на '+dateLabel(race.detail.fxOn,true)));
  }
  return wrapper;
}
// Неуверенные фразы («уточняется», «уточняйте у организатора», «не опубликовано») не показываем:
// общее предупреждение внизу карточки уже просит сверяться с организатором. Если известно — пишем, если нет — молчим.
const uncertainText=/уточня|уточнит|уточнен|не опубликован|не объявлен|пока не известн|неизвестн/i;
function confidentText(text) {
  if (!text) return '';
  const kept=String(text).split(/(?<=[.!?])\s+/).map(sentence=>{
    const parts=sentence.split(/;\s+/).filter(part=>!uncertainText.test(part));
    return parts.length?parts.join('; '):'';
  }).filter(Boolean).map(sentence=>/[.!?…»)]$/.test(sentence)?sentence:sentence+'.');
  const result=kept.join(' ');
  return result?result[0].toLocaleUpperCase('ru')+result.slice(1):'';
}
// Точку старта не показываем, если она только повторяет место из строки списка.
function repeatsPlace(text,place) {
  const words=value=>String(value||'').toLocaleLowerCase('ru').replace(/[.,;:«»"()]/g,' ').split(/\s+/).filter(word=>word.length>3);
  const own=words(text), known=new Set(words(place));
  return own.length>0&&own.every(word=>known.has(word));
}
function logistics(info,place='') {
  return [info.terrain,repeatsPlace(info.startPoint,place)?'':info.startPoint,info.bib,info.transfer,info.gear]
    .map(confidentText).filter(Boolean);
}
// Свободное описание — по предложению в абзац: «Старт на Миллер-стрит… » и «Лимит 7 часов.» — разные темы.
function noteParagraphs(text) {
  return confidentText(text).split(/(?<=[.!?…])\s+(?=[«"(]?[А-ЯЁA-Z0-9])/u).filter(Boolean);
}
// Описание забега — связный текст в 2–4 предложения, идёт первым абзацем блока «о забеге». Если описание
// есть, короткое примечание не показываем: всё особенное о старте описание уже говорит.
function raceDescription(info) {
  return confidentText(info.description);
}
function aboutParagraphs(race,info) {
  return [...(raceDescription(info)?[]:noteParagraphs(race.note)),...logistics(info,race.place)];
}
// Лотерея на слот (мейджоры) или отбор по времени (Бостон): объявленные даты приёма заявок и результатов
// на сезон, обычно следующий, а пока их нет — обычный период по прошлым сезонам.
function lotteryDetails(lottery) {
  if (!lottery) return null;
  const qualifying=lottery.kind==='qualifying';
  const box=make('p',{class:'race-lottery'});
  box.append(make('strong',{},(qualifying?'Отбор на '+lottery.season+' год по времени':'Лотерея на '+lottery.season+' год')));
  if (lottery.usual) {
    box.append(': '+(qualifying?'заявки ':'')+'обычно '+lottery.usual+'.');
    return box;
  }
  const span=lottery.opens&&lottery.closes?'заявки '+dateLabel(lottery.opens,true)+' – '+dateLabel(lottery.closes,true):
    lottery.opens?'заявки с '+dateLabel(lottery.opens,true):lottery.closes?'заявки до '+dateLabel(lottery.closes,true):'';
  const parts=[span,lottery.results?'результаты '+dateLabel(lottery.results,true):''].filter(Boolean);
  if (parts.length) box.append(': '+parts.join(', ')+'.');
  return box;
}
// Пока файл подробностей не пришёл, на месте описания — короткая надпись, при сбое — повтор.
function detailsNotice() {
  const notice=make('p',{class:'subtle race-details-wait',role:'status'});
  if (detailsState!=='failed') {notice.textContent='Загружаем описание…';return notice;}
  const retry=make('button',{type:'button',class:'plain-button race-details-retry'},'Повторить');
  retry.onclick=()=>loadDetails();
  notice.append('Не удалось загрузить описание. Если повтор не поможет, обновите страницу. ',retry);
  return notice;
}
// Корона мэрства: в строке старта — с подписью для мыши и экранного чтения, в карточке — только рисунок.
function crownMark(label='') {
  const mark=make('span',label?{class:'mayor-crown',role:'img','aria-label':label,title:label}:{class:'mayor-crown','aria-hidden':'true'});
  const icon=svg('svg',{viewBox:'0 0 24 20','aria-hidden':'true',focusable:'false'});
  icon.append(svg('path',{d:'M2.6 15.4 1 4.6a.8.8 0 0 1 1.3-.7L7 7.6l4.3-6.2a.85.85 0 0 1 1.4 0L17 7.6l4.7-3.7a.8.8 0 0 1 1.3.7l-1.6 10.8zM3 17h18v2.2H3z'}));
  mark.append(icon);
  return mark;
}
// Место старта с короной перед названием города с мэром. Только точное совпадение: «мэр рядом»
// виден в карточке. Корона и первое слово названия не разрываются переносом.
function fillPlace(place,race) {
  const text=Typography.text(placeLabel(race));
  const city=race.mayor&&!race.mayor.near?race.mayor.city:'';
  const plain=value=>value.toLocaleLowerCase('ru').replaceAll('ё','е').replace(/\s/g,' ');
  const found=city&&new RegExp('(^|[^\\p{L}-])'+plain(city)+'(?![\\p{L}-])','u').exec(plain(text));
  if (!found) {place.append(text);return;}
  const start=found.index+found[1].length,end=start+city.split(' ')[0].length;
  const word=make('span',{class:'mayor-word'});
  word.append(crownMark('Есть мэр'),text.slice(start,end));
  place.append(text.slice(0,start),word,text.slice(end));
}
function mayorLine(mayor) {
  const line=make('p',{class:'mayor-line'});
  const city=make('span',{class:'mayor-word'});
  city.append(crownMark(),mayor.city);
  line.append(mayor.near?'Есть мэр рядом · ':'Есть мэр · ',city);
  if (mayor.km!==undefined) line.append(' · '+(mayor.near?'набег\u00a0':'')+nf.format(mayor.km)+'\u00a0км');
  return line;
}
function racePlanning(race,slots) {
  const info=race.detail||{};
  const wrapper=make('div',{class:'race-planning'});
  // Порядок карточки: отметки команды и наша точка поддержки, дистанции, затем всё о забеге — текстом,
  // без ссылок и подзаголовков. Уточнять детали пользователь идёт на сайт по ссылке в названии забега,
  // а дата актуальности одна на весь сайт — в шапке.
  if (race.mayor) wrapper.append(mayorLine(race.mayor));
  const team=teamRaceSummary(race);
  if (team) wrapper.append(team);
  if (raceHasSupportPoint(race)) wrapper.append(supportBadge('course-support-point','Наша точка поддержки для всего забега'));
  const support=supportDetails(race);
  if (support) wrapper.append(support);
  wrapper.append(courseDetails(race,slots)||calendarButton(race,null));
  const about=raceAbout(race);
  if (about) wrapper.append(about);
  return wrapper;
}
function raceAbout(race) {
  const info=race.detail||{};
  const about=make('div',{class:'race-about'});
  if (info.cancelled===true) about.append(make('p',{class:'race-cancelled-note'},'Старт отменён организатором.'));
  const description=raceDescription(info);
  const ready=detailsState==='ready'||archiveIds.has(race.id);
  if (!ready) about.append(detailsNotice());
  else if (description) about.append(make('p',{class:'race-description'},description));
  const {state,upcoming,className,label,scheduleNote,reminderDate}=registrationPresentation(race);
  const registration=make('p',{class:'reg-summary'});
  // «Статус регистрации уточняется» не показываем: важно только, когда регистрация откроется.
  if (state!=='unknown'||upcoming) registration.append(make('strong',{class:className},label));
  const terms=[scheduleNote];
  if (info.deadline&&state!=='closed') {
    const timeZone=!race.abroad&&raceOffset(race)==='+03:00'?'мск':'по местному времени';
    terms.push('приём заявок до '+dateLabel(info.deadline)+(info.deadlineTime?', '+info.deadlineTime+' '+timeZone:''));
  }
  for (const term of terms.filter(Boolean)) {
    if (registration.childNodes.length) registration.append(' · ');
    registration.append(registration.childNodes.length?term:term[0].toLocaleUpperCase('ru')+term.slice(1));
  }
  if (registration.childNodes.length) about.append(registration);
  if (reminderDate) {
    const reminder=make('button',{type:'button',class:'plain-button registration-reminder'},'Напомнить в календаре');
    reminder.onclick=()=>downloadCalendarFile(registrationCalendarFile(race,reminderDate),'registraciya-'+reminderDate+'-'+race.id+'.ics');
    about.append(reminder);
  }
  const lottery=lotteryDetails(info.lottery);
  if (lottery) about.append(lottery);
  const registrationNote=confidentText(info.registrationNote);
  if (registrationNote) about.append(make('p',{},registrationNote));
  // Примечание показывается вместо отсутствующего описания, поэтому ждёт вместе с ним.
  if (ready) for (const paragraph of aboutParagraphs(race,info)) about.append(make('p',{},paragraph));
  return about.childElementCount?about:null;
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
  const offset=raceOffset(race,option?.region);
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
    'aria-label':option?label+' · '+optionLabel(option):label,title:'Добавить в календарь'});
  const icon=svg('svg',{viewBox:'0 0 20 20','aria-hidden':'true'});
  icon.append(svg('rect',{x:3,y:4.5,width:14,height:12.5,rx:2}),svg('path',{d:'M3 8.5h14M7 2.5v4M13 2.5v4'}));
  button.append(icon);
  button.onclick=()=>downloadCalendar(race,option);
  return button;
}
