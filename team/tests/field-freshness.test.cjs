const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../work/planning.js'),'utf8');
const script=name=>source.match(new RegExp('function '+name+'\\([^]*?(?=\\nfunction |$)'))[0];
function context(now='2026-12-08T12:00:00Z') {
  const make=(tag,attrs={},text='')=>({tag,attrs,children:[text],append(...items){this.children.push(...items);}});
  const ctx=vm.createContext({registrationNow:new Date(now),raceOptions:r=>r.detail.slots,
    dateLabel:d=>d,make});
  vm.runInContext(['priceValidity','fieldFreshness','fieldFreshnessElement'].map(script).join('\n'),ctx);
  return ctx;
}
function race(day='2027-05-01',on='2026-12-08') {
  return {start:day,detail:{slots:[{id:1,km:10,price:1000,time:'10:00'}]},
    fieldChecks:{price:{1:{on}},start:{1:{on,regulation:true}}}};
}
function line(r,field='price',ctx=context()) {return ctx.fieldFreshness(r).find(l=>l.field===field);}

test('fresh price is a single short line and regulation-based time names its basis',()=>{
  const ctx=context(),r=race();
  assert.equal(line(r).text,'Цены проверены сегодня');
  assert.equal(line(race('2027-05-01','2026-12-06')).text,'Цены проверены 2 дня назад');
  assert.match(line(r,'start').text,/по положению, проверено 2026-12-08/);
  assert.equal(ctx.fieldFreshnessElement(r).children.filter(c=>c?.tag==='p').length,2);
  r.fieldChecks.start[1].regulation=false;
  assert.equal(line(r,'start').text,'Время старта проверено сегодня');
});

test('14 days is inclusive far from the start; the 7-day threshold begins exactly 30 days before',()=>{
  assert.equal(line(race('2027-05-01','2026-11-24')).fresh,true);
  assert.equal(line(race('2027-05-01','2026-11-23')).fresh,false);
  assert.equal(line(race('2027-01-08','2026-11-24')).fresh,true); // 31 days
  assert.equal(line(race('2027-01-07','2026-11-30')).fresh,false); // 30 days, age 8
  assert.equal(line(race('2027-01-07','2026-12-01')).fresh,true);
  assert.match(line(race('2027-05-01','2026-11-23')).text,/по данным на 2026-11-23, уточните/);
});

test('Moscow midnight ages a field on an already-open page',()=>{
  const ctx=context('2026-12-08T20:59:59Z'),r=race('2027-01-07','2026-12-01');
  assert.equal(line(r,'price',ctx).fresh,true);
  assert.equal(ctx.fieldFreshness(r,new Date('2026-12-08T21:00:00Z'))[0].fresh,false);
  const NativeDate=Date;
  ctx.Date=class extends NativeDate{constructor(...args){super(...(args.length?args:['2026-12-08T21:00:00Z']));}};
  ctx.races=[r];ctx.registrationPresentation=()=>({state:'open',label:'Открыта'});
  ctx.publishedRaces=ctx.catalogRaces=ctx.races;ctx.raceIsPast=()=>false;
  let refreshes=0;ctx.refresh=()=>refreshes++;ctx.drawShortlist=()=>{};
  vm.runInContext(script('updateRegistrationClock'),ctx);
  ctx.updateRegistrationClock();ctx.updateRegistrationClock();
  assert.equal(refreshes,1);
});

test('missing ledger preserves the old UI; known ledger without confirmation asks the organiser',()=>{
  const ctx=context(),r=race();delete r.fieldChecks;
  assert.equal(ctx.fieldFreshness(r).length,0);
  assert.equal(ctx.fieldFreshnessElement(r),null);
  r.fieldChecks={price:{},start:{}};
  assert.equal(line(r).text,'Цены — уточните у организатора');
  assert.equal(line(r,'start').text,'Время старта — уточните у организатора');
});

test('partial, conflicting and future confirmations never claim the whole event is fresh',()=>{
  const r=race();r.detail.slots.push({id:2,km:5,price:500,time:'11:00'});
  assert.equal(line(r).fresh,false);
  assert.equal(line(r).on,null);
  r.fieldChecks.price[2]={on:'2026-11-23'};
  assert.equal(line(r).on,'2026-11-23');
  assert.equal(line(r).fresh,false);
  r.fieldChecks.price[2]={on:'2026-12-08',uncertain:true};
  assert.equal(line(r).fresh,false);
  r.fieldChecks.price[2]={on:'2026-12-09'};
  assert.equal(line(r).fresh,false);
});

test('an expired tariff keeps its own warning without a duplicate whole-card price warning',()=>{
  const r=race();r.detail.slots[0].priceUntil='2026-12-07';
  assert.equal(context().fieldFreshness(r).some(l=>l.field==='price'),false);
  r.detail.slots.push({id:2,km:5,price:500});r.fieldChecks.price[2]={on:'2026-12-08'};
  assert.equal(line(r).text,'Остальные цены проверены сегодня');
  assert.equal(context().fieldFreshness(r).length,2);
});
