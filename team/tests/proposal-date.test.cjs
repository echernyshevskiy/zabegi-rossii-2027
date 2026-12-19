const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const {test}=require('node:test');
const context=vm.createContext({teamConfig:null});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work/proposal_ui.js'),'utf8')+'\nglobalThis.parse=proposalDate;',context);
const value=text=>context.parse(text).value;
test('дату принимают в разных форматах и приводят к одной записи',()=>{
  for (const text of ['15.05.2027','15.5.2027','15.05.27','15/05/2027','15-05-2027','15 . 05 . 2027','2027-05-15','15.05','15 мая 2027',
    '15 мая','15 Мая 2027 г.','15 мая 2027 года',' 15\u00a0мая  2027 ']) assert.equal(value(text),'15 мая 2027',text);
  for (const text of ['05.2027','5.2027','05/2027','2027-05','05.27','май','Май 2027','мая 2027']) assert.equal(value(text),'май 2027',text);
  assert.equal(value('28.02.2027'),'28 февраля 2027');
});
test('свободный текст с 2027 годом остаётся как есть',()=>{
  for (const text of ['15–16 мая 2027','конец мая 2027','15.05.2027 – 16.05.2027','15-16.05.2027']) assert.equal(value(text),text);
});
test('непонятная дата называет причину',()=>{
  for (const text of ['15.05.2026','май 2028','2026-05-15','15 мая 26','осень 2026']) {assert.equal(value(text),'');assert.match(context.parse(text).error,/2027 год/);}
  for (const text of ['31.02.2027','29.02.2027','15.13.2027','13.2027','0.05.2027']) {assert.equal(value(text),'');assert.match(context.parse(text).error,/Такой даты нет/);}
  for (const text of ['скоро','летом','']) {assert.equal(value(text),'');assert.ok(context.parse(text).error);}
});
