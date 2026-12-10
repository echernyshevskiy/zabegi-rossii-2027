const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const assert=require('node:assert/strict');
const {test}=require('node:test');
const ctx=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work/catalog_helpers.js'),'utf8')+'\nglobalThis.ux=CatalogUX;',ctx);
const plain=value=>JSON.parse(JSON.stringify(value));

test('organizer: a public brand takes precedence over the accompanying legal person',()=>{
  const entries=plain(ctx.ux.organizers({org:'Беговой клуб DAGRUN / ИП Хаид Джафаров',name:'Зимний забег DAGRUN'}));
  assert.deepEqual(entries,[{key:'беговой клуб dagrun',label:'Беговой клуб DAGRUN',byRace:false}]);
});
test('organizer: legal-only and personal organizers remain findable by the race name',()=>{
  for(const org of ['ИП Тульских Вадим Геннадьевич','Акимов Андрей Васильевич']){
    const [entry]=ctx.ux.organizers({org,name:'Вышний Волочёк Race 2027'});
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
test('month: a multi-day race appears once, with a carry-over entry in the next month',()=>{
  const race={id:1,start:'2027-05-29',end:'2027-06-02'};
  const dates=['2027-05-28','2027-05-29','2027-05-30','2027-05-31'];
  assert.deepEqual(dates.map(day=>ctx.ux.entriesOnDay([race],day,'2027-05-01').length),[0,1,0,0]);
  assert.equal(ctx.ux.entriesOnDay([race],'2027-06-01','2027-06-01').length,1);
  assert.equal(ctx.ux.entriesOnDay([race],'2027-06-02','2027-06-01').length,0);
});
test('month: overlapping starts are retained, with no duplicate in later day cells',()=>{
  const races=[{id:1,start:'2027-05-01',end:'2027-05-29'},{id:2,start:'2027-05-01',end:'2027-05-01'},
    {id:3,start:'2027-05-02',end:'2027-05-03'}];
  assert.deepEqual(plain(ctx.ux.entriesOnDay(races,'2027-05-01','2027-05-01')).map(x=>x.id),[1,2]);
  assert.deepEqual(plain(ctx.ux.entriesOnDay(races,'2027-05-02','2027-05-01')).map(x=>x.id),[3]);
});
