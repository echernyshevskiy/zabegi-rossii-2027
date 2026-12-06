// При настроенном хранилище только таблица определяет точки; статические флаги не смешиваются с ней.
function raceSupportPoints(race) {
  if (!teamConfig) return [];
  return (teamReadState.snapshot?.supportPoints||[]).filter(point=>point.raceId===race.id&&
    (point.distanceId===null||race.detail?.slots?.some(slot=>slot.id===point.distanceId)));
}
function raceHasSupportPoint(race) {
  return teamConfig?raceSupportPoints(race).some(point=>point.distanceId===null):race.detail?.supportPoint===true;
}
function distanceHasSupportPoint(race,option) {
  return teamConfig?raceSupportPoints(race).some(point=>point.distanceId===null||point.distanceId===option.id):option.supportPoint===true;
}
function supportBadge(className,label='Наша точка поддержки') {
  const badge=make('span',{class:className});
  const icon=svg('svg',{viewBox:'0 0 24 24','aria-hidden':'true',focusable:'false'});
  icon.append(svg('use',{href:'#support-handshake'}));
  badge.append(icon,make('span',{},label));
  return badge;
}
function supportDetails(race) {
  if (!teamConfig) return null;
  const points=raceSupportPoints(race);
  if (!points.length) return null;
  const section=make('section',{class:'support-details','aria-label':'Точки поддержки команды'});
  section.append(make('h3',{},'Точки поддержки команды'));
  for (const point of points) {
    const slot=race.detail?.slots?.find(slot=>slot.id===point.distanceId);
    const block=make('div',{class:'support-details-point'});
    block.append(supportBadge('course-support-point',slot?optionLabel(slot):'Для всего забега'));
    if (Object.hasOwn(point,'place')) {
      const list=make('dl');
      for (const [label,field] of [['Где','place'],['Время работы','hours'],['Что есть','supplies'],['Контакт или чат','contact']]) {
        if (point[field]) list.append(make('dt',{},label),make('dd',{},point[field]));
      }
      if (list.childElementCount) block.append(list);
    }
    section.append(block);
  }
  return section;
}
