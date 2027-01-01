const calendarYear=Number(races[0]?.start.slice(0,4)??2027);
const calendarToday=new Date();
const agendaDateFormat=new Intl.DateTimeFormat('ru-RU',{
  weekday:'long',day:'numeric',month:'long',timeZone:'UTC'
});
const monthLocations=['в январе','в феврале','в марте','в апреле','в мае','в июне',
  'в июле','в августе','в сентябре','в октябре','в ноябре','в декабре'];
const monthPreviewLanes=3;
function catalogHashMode() {
  const anchor=TeamDiagnostics.anchor(location.hash);
  return anchor==='map-title'?'map':anchor==='calendar-month'?'month':anchor==='catalog'?'list':null;
}
let catalogMode=catalogHashMode()||'list';
let calendarMonth=calendarToday.getFullYear()===calendarYear?calendarToday.getMonth()+1:1;
let agendaDay='';

function dayKey(month,day) {
  return new Date(Date.UTC(calendarYear,month-1,day)).toISOString().slice(0,10);
}
function dayLabel(day) {
  return agendaDateFormat.format(new Date(day));
}
function racesOnDay(list,day) {
  return list.filter(race=>race.start<=day&&day<=race.end);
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
  return cell;
}
function continuationIcon(before) {
  const icon=svg('svg',{viewBox:'0 0 12 12','aria-hidden':'true'});
  icon.append(svg('path',{d:before?'M8 2 4 6l4 4':'M4 2l4 4-4 4'}));
  return icon;
}
function monthWeekEvents(week) {
  const row=make('tr',{class:'month-events-row'});
  const cell=make('td',{colspan:7});
  const dates=week.days.filter(Boolean);
  const panel=make('div',{class:'month-week-events',role:'group',
    'aria-label':'Забеги недели '+dateLabel(dates[0])+' — '+dateLabel(dates.at(-1))});
  const rows=Math.max(1,Math.min(week.laneCount,monthPreviewLanes)+(week.laneCount>monthPreviewLanes?1:0));
  for (const [index,day] of week.days.entries()) panel.append(make('div',{
    class:'month-week-column'+(index>4?' weekend':'')+(!day?' outside':''),
    style:'grid-column:'+(index+1)+';grid-row:1 / '+(rows+1),'aria-hidden':'true'}));
  for (const segment of week.segments.filter(segment=>segment.lane<monthPreviewLanes)) {
    const {race,startColumn,endColumn,lane,continuesBefore,continuesAfter}=segment;
    const label=[race.name,dateText(race),kinds[race.kind],
      continuesBefore?'Продолжается с предыдущей недели или месяца':'',
      continuesAfter?'Продолжится на следующей неделе или в следующем месяце':''].filter(Boolean).join(' · ');
    const event=make('button',{type:'button',class:'month-span type '+colors[race.kind]+
      (continuesBefore?' continues-before':'')+(continuesAfter?' continues-after':''),
      style:'grid-column:'+startColumn+' / '+(endColumn+1)+';grid-row:'+(lane+1),
      'aria-label':label,title:label,'data-month-race':race.id});
    if (continuesBefore) event.append(continuationIcon(true));
    event.append(make('span',{class:'month-span-name'},race.name));
    if (continuesAfter) event.append(continuationIcon(false));
    event.onclick=()=>showRace(race.id,segment.startDate);
    panel.append(event);
  }
  for (const [index,day] of week.days.entries()) {
    if (!day) continue;
    const hidden=week.segments.filter(segment=>segment.lane>=monthPreviewLanes&&
      segment.startColumn<=index+1&&segment.endColumn>=index+1).length;
    if (!hidden) continue;
    const more=make('button',{type:'button',class:'month-week-more',
      style:'grid-column:'+(index+1)+';grid-row:'+(monthPreviewLanes+1),
      'aria-label':dayLabel(day)+' · показать все забеги, скрыто '+hidden},'Ещё '+hidden);
    more.onclick=()=>openMonthDay(day);
    panel.append(more);
  }
  cell.append(panel);row.append(cell);
  return row;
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
  const days=new Date(Date.UTC(calendarYear,calendarMonth,0)).getUTCDate();
  const weeks=CatalogUX.monthWeeks(list,dayKey(calendarMonth,1),dayKey(calendarMonth,days));
  const table=get('month-view-days');
  const heading=months[calendarMonth-1]+' '+calendarYear;
  if (get('month-view-heading').textContent!==heading) get('month-view-heading').textContent=heading;
  get('month-prev').disabled=!adjacentCatalogMonth(-1);
  get('month-next').disabled=!adjacentCatalogMonth(1);
  const empty=get('month-view-empty');
  empty.hidden=Boolean(list.length);
  empty.textContent=Typography.text((!pastPeriod&&!catalogRaces.some(race=>inMonth(race,calendarMonth))&&'Старты в этом месяце ещё собираем.')||
    (!matchingWithoutMonth.length&&filterEmptyMessage())||
    'В этом месяце нет забегов по выбранным фильтрам.');
  get('month-view-hint').hidden=!list.length||Boolean(agendaDay);
  const rows=[];
  for (const week of weeks) {
    const row=make('tr',{class:'month-dates-row'});
    for (const day of week.days) {
      row.append(day?monthDayCell(Number(day.slice(8)),racesOnDay(list,day)):
        make('td',{class:'month-day-outside','aria-hidden':'true'}));
    }
    rows.push(row,monthWeekEvents(week));
  }
  table.replaceChildren(...rows);
}
function drawCatalog() {
  // Reveal before measuring map geometry; synchronous rendering finishes before paint.
  get('catalog-content').hidden=false;
  const monthly=catalogMode==='month';
  const monthFilter=Number(controls.month.value);
  if (monthFilter) calendarMonth=monthFilter;
  get('catalog').dataset.view=catalogMode;
  for (const mode of ['list','map','month']) get('catalog-view-'+mode).setAttribute('aria-pressed',String(catalogMode===mode));
  get('catalog-list-panel').hidden=catalogMode==='map';
  get('catalog-map').hidden=catalogMode!=='map';
  get('calendar-month').hidden=!monthly;
  if (monthly) drawMonths(matchingWithoutMonth);
  if (catalogMode==='map') drawMap();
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
  drawFilterResults(visible.length,otherMonths,catalogRaces.length);
  const agendaOpen=monthly&&Boolean(agendaDay);
  get('month-agenda').hidden=!agendaOpen;
  if (agendaOpen) get('month-agenda-heading').textContent=dayLabel(agendaDay);
  get('catalog-rows').hidden=monthly&&!agendaOpen;
  get('result-count').textContent=Typography.text(agendaOpen?dayLabel(agendaDay)+' · '+raceCount(rows.length):
    monthly?raceCount(scope.length)+' '+monthLocations[calendarMonth-1]:
    'Показано '+scope.length+' из '+catalogRaces.length);
  const content=catalogMode==='map'?[]:rows.map(raceRow);
  // The shared empty state and recovery actions live above all three views.
  get('races').replaceChildren(...content);
  get('catalog-loading').hidden=true;
  updateArchiveFeedback();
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
function adjacentCatalogMonth(delta) {
  if (pastPeriod) {
    const months=activeArchiveMonths();
    return months[months.indexOf(calendarMonth)-delta];
  }
  const next=calendarMonth+delta;
  return next>=1&&next<=12?next:0;
}
function stepCalendarMonth(delta) {
  const next=adjacentCatalogMonth(delta);
  if (!next) return;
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
  const mode=catalogHashMode();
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
