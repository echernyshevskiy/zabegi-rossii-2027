const calendarYear=Number(races[0]?.start.slice(0,4)??2027);
const calendarToday=new Date();
const agendaDateFormat=new Intl.DateTimeFormat('ru-RU',{
  weekday:'long',day:'numeric',month:'long',timeZone:'UTC'
});
const monthLocations=['в январе','в феврале','в марте','в апреле','в мае','в июне',
  'в июле','в августе','в сентябре','в октябре','в ноябре','в декабре'];
const monthPreviewLimit=2;
let catalogMode=location.hash==='#calendar-month'?'month':location.hash==='#map-title'?'map':'list';
let calendarMonth=calendarToday.getFullYear()===calendarYear?calendarToday.getMonth()+1:1;
let agendaDay='';

function dayKey(month,day) {
  return new Date(Date.UTC(calendarYear,month-1,day)).toISOString().slice(0,10);
}
function dayLabel(day) {
  return agendaDateFormat.format(new Date(day));
}
function racesOnDay(list,day) {
  return CatalogUX.entriesOnDay(list,day,dayKey(calendarMonth,1));
}
function controlForDay(day) {
  return get('month-view-days').querySelector('[data-month-day="'+day+'"]');
}
function openMonthDay(day) {
  agendaDay=day;
  drawCatalog();
  const heading=get('month-agenda-heading');
  heading.focus({preventScroll:true});
  heading.scrollIntoView({block:'nearest'});
}
function monthDayCell(day,list) {
  const cell=make('td',{class:'month-view-day'});
  const date=dayKey(calendarMonth,day);
  if (!list.length) {
    cell.append(make('time',{class:'month-day-number',datetime:date},String(day)));
    return cell;
  }
  const dayButton=make('button',{type:'button',class:'month-day-button','data-month-day':date,
    'aria-label':dayLabel(date)+' · '+raceCount(list.length),'aria-controls':'catalog-rows',
    'aria-pressed':String(agendaDay===date)});
  dayButton.append(make('time',{class:'month-day-number',datetime:date},String(day)),
    make('span',{class:'month-day-count','aria-hidden':'true'},String(list.length)));
  dayButton.onclick=()=>openMonthDay(date);
  cell.append(dayButton);
  const events=make('ul',{class:'month-day-events',role:'list'});
  for (const race of list.slice(0,monthPreviewLimit)) {
    const period=race.end>date?(race.start<date?'Продолжается до ':'До ')+dateLabel(race.end):'';
    const item=make('li');
    const event=make('button',{type:'button',class:'month-race type '+colors[race.kind],
      'aria-label':[race.name,dayLabel(date),period,kinds[race.kind]].filter(Boolean).join(' · ')},
    race.name);
    if (period) event.append(make('span',{class:'month-race-period'},period));
    event.onclick=()=>showRace(race.id,date);
    item.append(event);
    events.append(item);
  }
  const more=list.length-monthPreviewLimit;
  if (more>0) {
    const item=make('li');
    const button=make('button',{type:'button',class:'month-day-more',
      'aria-label':dayLabel(date)+' · показать все забеги ('+list.length+')'},'Ещё '+more);
    button.onclick=()=>openMonthDay(date);
    item.append(button);
    events.append(item);
  }
  cell.append(events);
  return cell;
}
function drawMonthMatches(list) {
  const panel=get('month-view-matches');
  const buttons=[];
  if (!list.length) {
    for (const [index, name] of months.entries()) {
      const month=index+1;
      if (month===calendarMonth) continue;
      const count=matchingWithoutMonth.filter(race=>inMonth(race,month)).length;
      if (!count) continue;
      const button=make('button',{type:'button',class:'plain-button',
        'aria-label':'Открыть месяц '+name+' · '+raceCount(count)},name+' · '+raceCount(count));
      button.onclick=()=>{
        selectCalendarMonth(month);
        get('month-view-heading').focus();
      };
      buttons.push(button);
    }
  }
  panel.replaceChildren(...buttons);
  panel.hidden=buttons.length===0;
  return buttons.length>0;
}
function drawMonthGrid(list) {
  const first=new Date(dayKey(calendarMonth,1));
  const offset=(first.getUTCDay()+6)%7;
  const days=new Date(Date.UTC(calendarYear,calendarMonth,0)).getUTCDate();
  const weeks=Math.ceil((offset+days)/7);
  const table=get('month-view-days');
  const heading=months[calendarMonth-1]+' '+calendarYear;
  if (get('month-view-heading').textContent!==heading) get('month-view-heading').textContent=heading;
  get('month-prev').disabled=calendarMonth===1;
  get('month-next').disabled=calendarMonth===12;
  const empty=get('month-view-empty');
  empty.hidden=Boolean(list.length);
  empty.textContent=(!races.some(race=>inMonth(race,calendarMonth))&&'Старты в этом месяце ещё собираем.')||
    (!matchingWithoutMonth.length&&filterEmptyMessage())||
    'В этом месяце нет забегов по выбранным фильтрам.';
  get('month-view-hint').hidden=!list.length||Boolean(agendaDay);
  const rows=[];
  for (let week=0;week<weeks;week++) {
    const row=make('tr');
    for (let weekday=0;weekday<7;weekday++) {
      const day=week*7+weekday-offset+1;
      row.append(day<1||day>days?make('td',{class:'month-day-outside','aria-hidden':'true'}):
        monthDayCell(day,CatalogUX.entriesOnDay(list,dayKey(calendarMonth,day),dayKey(calendarMonth,1))));
    }
    rows.push(row);
  }
  table.replaceChildren(...rows);
}
function drawCatalog() {
  const monthly=catalogMode==='month';
  const monthFilter=Number(controls.month.value);
  if (monthFilter) calendarMonth=monthFilter;
  get('catalog').dataset.view=catalogMode;
  for (const mode of ['list','map','month']) get('catalog-view-'+mode).setAttribute('aria-pressed',String(catalogMode===mode));
  get('catalog-list-panel').hidden=catalogMode==='map';
  get('catalog-map').hidden=catalogMode!=='map';
  get('calendar-month').hidden=!monthly;
  drawMonths(matchingWithoutMonth);
  let scope=visible;
  let rows=visible;
  let otherMonths=false;
  if (monthly) {
    scope=visible.filter(race=>inMonth(race,calendarMonth));
    rows=agendaDay&&monthOf(agendaDay)===calendarMonth?racesOnDay(scope,agendaDay):[];
    if (!rows.length) agendaDay='';
    drawMonthGrid(scope);
    otherMonths=drawMonthMatches(scope);
  }
  drawFilterResults(visible.length,otherMonths);
  const agendaOpen=monthly&&Boolean(agendaDay);
  get('month-agenda').hidden=!agendaOpen;
  if (agendaOpen) get('month-agenda-heading').textContent=dayLabel(agendaDay);
  get('catalog-rows').hidden=monthly&&!agendaOpen;
  get('result-count').textContent=agendaOpen?dayLabel(agendaDay)+' · '+raceCount(rows.length):
    monthly?raceCount(scope.length)+' '+monthLocations[calendarMonth-1]:
    'Показано '+scope.length+' из '+races.length;
  const content=rows.map(raceRow);
  // The shared empty state and recovery actions live above all three views.
  get('races').replaceChildren(...content);
}
function showMonthRace(id,day) {
  const race=visible.find(candidate=>candidate.id===id);
  if (!race) return false;
  if (!inMonth(race,calendarMonth)) calendarMonth=monthOf(race.start);
  const firstDay=dayKey(calendarMonth,1);
  agendaDay=day||(race.start<firstDay?firstDay:race.start);
  drawCatalog();
  return true;
}
function setCatalogMode(mode) {
  if (catalogMode===mode) return;
  catalogMode=mode;
  drawCatalog();
}
function selectCalendarMonth(next) {
  calendarMonth=next;
  agendaDay='';
  controls.month.value=String(next);
  refresh();
}
function stepCalendarMonth(delta) {
  const next=calendarMonth+delta;
  if (next<1||next>12) return;
  const previousFocus=document.activeElement;
  selectCalendarMonth(next);
  if (previousFocus.disabled) get(delta<0?'month-next':'month-prev').focus({preventScroll:true});
}
get('catalog-view-list').onclick=()=>setCatalogMode('list');
get('catalog-view-map').onclick=()=>setCatalogMode('map');
get('catalog-view-month').onclick=()=>setCatalogMode('month');
get('month-prev').onclick=()=>stepCalendarMonth(-1);
get('month-next').onclick=()=>stepCalendarMonth(1);
get('month-agenda-back').onclick=()=>{
  const day=agendaDay;
  agendaDay='';
  drawCatalog();
  controlForDay(day)?.focus();
};
function openCatalogHash() {
  const mode=location.hash==='#map-title'?'map':location.hash==='#calendar-month'?'month':location.hash==='#catalog'?'list':null;
  if (!mode) return;
  setCatalogMode(mode);
  const target=get(mode==='map'?'map-title':mode==='month'?'month-view-heading':'catalog-title');
  target.focus({preventScroll:true});
  target.scrollIntoView({block:'start'});
}
window.addEventListener('hashchange',openCatalogHash);
// Also reveal a hidden view when its existing hash is clicked again.
for (const link of document.querySelectorAll('.mast nav a')) link.addEventListener('click',event=>{
  if (link.hash===location.hash) {event.preventDefault();openCatalogHash();}
});
