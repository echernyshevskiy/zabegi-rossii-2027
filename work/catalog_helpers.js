const CatalogUX=(()=>{
  // Имена частных лиц сборка на страницу не отдаёт: вместо них приходит orgPrivate, и такой
  // старт ищется в фильтре организаторов по названию забега.
  const legal=/^(?:ИП|ООО|АНО|АНСО)\s+/u;
  const key=name=>name.toLocaleLowerCase('ru').replaceAll('ё','е').trim();
  function organizers(race) {
    const canonical=Array.isArray(race.organizers)?race.organizers:null;
    if (canonical&&!canonical.length&&race.orgPrivate) return [{key:'race:'+key(race.name),label:race.name,byRace:true,aliases:[]}];
    const parts=canonical?canonical.map(entry=>entry.name):(race.org||'').split(/\s+\/\s+/).map(name=>name.trim()).filter(Boolean);
    const brands=parts.filter(name=>!legal.test(name));
    return (brands.length?brands:parts).map(name=>{
      const byRace=/^ИП\s/u.test(name);
      const aliases=canonical?.find(entry=>entry.name===name)?.aliases||[name];
      return {key:key(name),label:byRace?race.name:name.replace(legal,'').replace(/^«(.*)»$/u,'$1'),byRace,aliases};
    });
  }
  function monthWeeks(list,firstDay,lastDay) {
    const dayMs=86400000;
    const dayNumber=date=>Date.parse(date+'T00:00:00Z')/dayMs;
    const dateKey=day=>new Date(day*dayMs).toISOString().slice(0,10);
    const first=dayNumber(firstDay),last=dayNumber(lastDay);
    const offset=(new Date(first*dayMs).getUTCDay()+6)%7;
    const previousLanes=new Map(),weeks=[];
    for (let start=first-offset;start<=last;start+=7) {
      const end=start+6;
      const segments=list.filter(race=>race.start<=dateKey(Math.min(end,last))&&race.end>=dateKey(Math.max(start,first)))
        .map(race=>{
          const from=Math.max(dayNumber(race.start),start,first),to=Math.min(dayNumber(race.end),end,last);
          return {race,startColumn:from-start+1,endColumn:to-start+1,startDate:dateKey(from),endDate:dateKey(to),
            continuesBefore:race.start<dateKey(from),continuesAfter:race.end>dateKey(to)};
        }).sort((a,b)=>Number(b.continuesBefore)-Number(a.continuesBefore)||
          (a.continuesBefore?(previousLanes.get(a.race.id)??0)-(previousLanes.get(b.race.id)??0):0)||
          a.startColumn-b.startColumn||(b.endColumn-b.startColumn)-(a.endColumn-a.startColumn)||a.race.id-b.race.id);
      const laneEnds=[];
      for (const segment of segments) {
        let lane=laneEnds.findIndex(end=>end<segment.startColumn);
        if (lane<0) lane=laneEnds.length;
        laneEnds[lane]=segment.endColumn;
        segment.lane=lane;
        previousLanes.set(segment.race.id,lane);
      }
      weeks.push({days:Array.from({length:7},(_,i)=>start+i<first||start+i>last?null:dateKey(start+i)),
        segments,laneCount:laneEnds.length});
    }
    return weeks;
  }
  return {organizers,monthWeeks};
})();
