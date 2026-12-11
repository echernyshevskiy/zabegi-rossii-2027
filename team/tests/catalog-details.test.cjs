const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const assert=require('node:assert/strict');
const {test}=require('node:test');
const ctx=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work/catalog_helpers.js'),'utf8')+'\nglobalThis.ux=CatalogUX;',ctx);
const plain=value=>JSON.parse(JSON.stringify(value));

test('organizer: a public brand takes precedence over the accompanying legal person',()=>{
  const entries=plain(ctx.ux.organizers({org:'Беговой клуб DAGRUN / ИП Хаид Джафаров',name:'Зимний забег DAGRUN'}));
  assert.deepEqual(entries,[{key:'беговой клуб dagrun',label:'Беговой клуб DAGRUN',byRace:false,aliases:['Беговой клуб DAGRUN']}]);
});
test('organizer: legal-only and personal organizers remain findable by the race name',()=>{
  for(const race of [{org:'ИП Тульских Вадим Геннадьевич'},{org:'',organizers:[],orgPrivate:true}]){
    const [entry]=ctx.ux.organizers({...race,name:'Вышний Волочёк Race 2027'});
    assert.equal(entry.label,'Вышний Волочёк Race 2027');
    assert.equal(entry.byRace,true);
    assert.ok(entry.key);
  }
  assert.equal(ctx.ux.organizers({org:'ООО «Камнеград Нижний Новгород»',name:'Старт'})[0].label,'Камнеград Нижний Новгород');
});
test('organizer: joint brands remain separate choices; empty data does not invent a brand',()=>{
  assert.deepEqual(plain(ctx.ux.organizers({org:'Лига Героев / Красмарафон',name:'Старт'})).map(x=>x.label),['Лига Героев','Красмарафон']);
  assert.deepEqual(plain(ctx.ux.organizers({org:'',name:'Старт'})),[]);
});
test('organizer: canonical build identities keep aliases searchable without duplicate choices',()=>{
  const race={org:'Altai Ultra-Trail',name:'Белый трейл',organizers:[
    {id:'org:altai-ultra-trail',name:'Altai Ultra-Trail',aliases:['AUT','Taiga Trail Series']}]};
  const entries=plain(ctx.ux.organizers(race));
  assert.equal(entries.length,1);
  assert.equal(entries[0].label,'Altai Ultra-Trail');
  assert.deepEqual(entries[0].aliases,['AUT','Taiga Trail Series']);
});
const weeks=(races,first,last)=>plain(ctx.ux.monthWeeks(races,first,last));
test('month spans: split at week boundaries and clip to month with continuation flags',()=>{
  const race={id:1,start:'2027-05-29',end:'2027-06-02'};
  const may=weeks([race],'2027-05-01','2027-05-31').flatMap(week=>week.segments);
  assert.deepEqual(may.map(({startColumn,endColumn,continuesBefore,continuesAfter})=>
    [startColumn,endColumn,continuesBefore,continuesAfter]),[[6,7,false,true],[1,1,true,true]]);
  const june=weeks([race],'2027-06-01','2027-06-30').flatMap(week=>week.segments);
  assert.equal(june.length,1);
  assert.deepEqual([june[0].startColumn,june[0].endColumn,june[0].continuesBefore,june[0].continuesAfter],[2,3,true,false]);
});
test('month spans: inclusive dates do not overlap on the same lane',()=>{
  const races=[{id:1,start:'2027-01-04',end:'2027-01-06'},
    {id:2,start:'2027-01-06',end:'2027-01-08'},{id:3,start:'2027-01-07',end:'2027-01-07'}];
  const week=weeks(races,'2027-01-01','2027-01-31').find(week=>week.segments.length===3);
  assert.equal(week.laneCount,2);
  for(const a of week.segments) for(const b of week.segments){
    if(a===b||a.lane!==b.lane)continue;
    assert.ok(a.endColumn<b.startColumn||b.endColumn<a.startColumn);
  }
});
test('month spans: disjoint single-day races share a lane and input order does not affect layout',()=>{
  const races=[{id:2,start:'2027-01-06',end:'2027-01-06'},{id:1,start:'2027-01-04',end:'2027-01-04'}];
  const a=weeks(races,'2027-01-01','2027-01-31');
  assert.deepEqual(a,weeks([...races].reverse(),'2027-01-01','2027-01-31'));
  assert.ok(a.flatMap(week=>week.segments).every(segment=>segment.lane===0));
});
test('month spans: leap February has all 29 days exactly once and no out-of-month dates',()=>{
  const grid=weeks([{id:1,start:'2028-01-31',end:'2028-03-01'}],'2028-02-01','2028-02-29');
  const days=grid.flatMap(week=>week.days).filter(Boolean);
  assert.equal(days.length,29);assert.equal(new Set(days).size,29);
  assert.equal(days[0],'2028-02-01');assert.equal(days.at(-1),'2028-02-29');
  assert.ok(grid.flatMap(week=>week.segments).every(segment=>segment.continuesBefore&&segment.continuesAfter));
});
test('month spans: dense weeks retain all races in distinct lanes for the more action',()=>{
  const races=Array.from({length:6},(_,i)=>({id:i+1,start:'2027-05-10',end:'2027-05-12'}));
  const week=weeks(races,'2027-05-01','2027-05-31').find(week=>week.segments.length);
  assert.equal(week.segments.length,6);assert.equal(week.laneCount,6);
  assert.deepEqual(week.segments.filter(segment=>segment.lane>=3).map(segment=>segment.race.id),[4,5,6]);
});
