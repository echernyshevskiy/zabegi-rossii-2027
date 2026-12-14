const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const assert=require('node:assert/strict');
const {test}=require('node:test');
const ctx=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work/typography.js'),'utf8')+'\nglobalThis.T=Typography;',ctx);
// «_» в ожиданиях — неразрывный пробел.
const nb=text=>ctx.T.text(text).replaceAll(' ','_');

test('typography: short prepositions, conjunctions and particles stick to the next word',()=>{
  assert.equal(nb('Старт в полночь и финиш на набережной'),'Старт в_полночь и_финиш на_набережной');
  assert.equal(nb('В Москве для детей без родителей'),'В_Москве для_детей без_родителей');
  assert.equal(nb('Если бы он же знал'),'Если_бы_он_же_знал');
});
test('typography: numbers keep their units, months, currency and digit groups',()=>{
  assert.equal(nb('Набор высоты — 1100 и 2000 м.'),'Набор высоты_— 1100_и_2000_м.');
  assert.equal(nb('Приём заявок до 29 декабря 2026'),'Приём заявок до_29_декабря 2026');
  assert.equal(nb('≈ 19 400 ₽'),'≈_19_400_₽');
  assert.equal(nb('5, 10, 15 км и 21,1 км'),'5, 10, 15_км_и_21,1_км');
  assert.equal(nb('№ 248'),'№_248');
});
test('typography: a dash never starts a line, abbreviations and initials stay together',()=>{
  assert.equal(nb('500 м – 50 км'),'500_м_– 50_км');
  assert.equal(nb('А. С. Пушкин, г. Москва, т. е. так'),'А._С._Пушкин, г._Москва, т._е. так');
});
test('typography: capitalised abbreviations and Latin names are left as they are',()=>{
  assert.equal(nb('по курсу ЦБ на 12 декабря'),'по_курсу ЦБ на_12_декабря');
  assert.equal(nb('Power of Running'),'Power of Running');
});
test('typography: only spaces change; repeated runs and non-text values are safe',()=>{
  const source='Массовый старт в полночь. Семейный забег начинается вечером 31 декабря 2026 года.';
  const once=ctx.T.text(source);
  assert.equal(once.replaceAll(' ',' '),source);
  assert.equal(ctx.T.text(once),once);
  assert.equal(ctx.T.text(''),'');
  assert.equal(ctx.T.text(undefined),undefined);
});
