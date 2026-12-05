// Хранилище избранного: чистые преобразования и localStorage без обращения к DOM.
const ShortlistStorage=(()=>{
  const key='russia-races-2027-shortlist-v5';
  const oldKey='russia-races-2027-shortlist-v4';
  const optionKey=option=>option?'distance:'+option.id:null;
  const strings=value=>Array.isArray(value)?value.filter(item=>typeof item==='string'):[];
  function parse(items) {
    return new Map(items.filter(entry=>Array.isArray(entry)&&typeof entry[0]==='string'&&entry[1]&&typeof entry[1]==='object')
      .map(([id,entry])=>[id,{want:entry.want===true,bought:new Set(strings(entry.bought)),previous:strings(entry.previous)}]));
  }
  function migrate(records,races) {
    const options=new Map(races.map(race=>[String(race.id),race.detail||{}]));
    const migrated=new Map();
    for (const [id,entry] of records) {
      const detail=options.get(id)||{};
      const aliases=new Map(), replacements=new Map();
      for (const option of [...(detail.slots||[]),...(detail.retiredSlots||[])]) {
        const target=option.replacedBy?optionKey({id:option.replacedBy}):optionKey(option);
        for (const alias of option.legacyKeys||[]) aliases.set(JSON.stringify(alias),target);
        // При уточнениях после этапа 2 покупки уже хранятся по постоянному номеру.
        if (option.replacedBy) replacements.set(optionKey(option),target);
      }
      const convert=token=>replacements.get(token)||aliases.get(token)||token;
      // Нераспознанные старые покупки сохраняем: без догадок по округлению или названию.
      migrated.set(id,{want:entry.want,bought:new Set([...entry.bought].map(convert)),
        previous:[...new Set(entry.previous.map(convert))]});
    }
    return migrated;
  }
  function write(storage,records) {
    try {storage.setItem(key,JSON.stringify([...records].map(([id,entry])=>
      [id,{want:entry.want,bought:[...entry.bought],previous:entry.previous}])));return true;} catch {return false;}
  }
  function read(storage,races,legacyRaceIds) {
    function load(name) {
      try {const items=JSON.parse(storage.getItem(name));return Array.isArray(items)?items:null;} catch {return null;}
    }
    let records;
    const current=load(key),v4=current?null:load(oldKey);
    if (current||v4) records=parse(current||v4);
    else {
      const v3=load('russia-races-2027-shortlist-v3'),v2=load('russia-races-2027-shortlist-v2');
      const legacy=v3?parse(v3):new Map(v2?v2.filter(e=>Array.isArray(e)&&typeof e[0]==='string'&&strings(e[1]).length)
        .map(([id,options])=>[id,{want:true,bought:new Set(),previous:strings(options)}]):
        strings(load('russia-races-2027-shortlist-v1')).map(id=>[id,{want:true,bought:new Set(),previous:[]}]));
      records=new Map();
      for (const [oldId,entry] of legacy) {
        const id=legacyRaceIds[oldId];
        if (!id) continue;
        const previous=records.get(String(id));
        records.set(String(id),previous?{want:previous.want||entry.want,
          bought:new Set([...previous.bought,...entry.bought]),previous:[...new Set([...previous.previous,...entry.previous])]}:entry);
      }
    }
    const migrated=migrate(records,races);
    // v4 и более старые ключи не удаляем даже после успешного сохранения v5.
    // Если браузер запретил запись, мигрированные отметки всё равно работают в памяти.
    if (records.size||current) write(storage,migrated);
    return migrated;
  }
  return {key,oldKey,optionKey,read,write,migrate};
})();
