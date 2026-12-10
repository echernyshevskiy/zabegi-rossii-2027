const CatalogUX=(()=>{
  const people=new Set(['Акимов Андрей Васильевич','Артём Панкратов','Григорий Красавин']);
  const legal=/^(?:ИП|ООО|АНО|АНСО)\s+/u;
  const key=name=>name.toLocaleLowerCase('ru').replaceAll('ё','е').trim();
  function organizers(race) {
    const parts=(race.org||'').split(/\s+\/\s+/).map(name=>name.trim()).filter(Boolean);
    const brands=parts.filter(name=>!legal.test(name)&&!people.has(name));
    return (brands.length?brands:parts).map(name=>{
      const byRace=/^ИП\s/u.test(name)||people.has(name);
      return {key:key(name),label:byRace?race.name:name.replace(legal,'').replace(/^«(.*)»$/u,'$1'),byRace};
    });
  }
  // One entry per month, including a carry-over on the first day of a month.
  function entriesOnDay(list,day,firstDay) {
    return list.filter(race=>(race.start<firstDay?firstDay:race.start)===day);
  }
  return {organizers,entriesOnDay};
})();
