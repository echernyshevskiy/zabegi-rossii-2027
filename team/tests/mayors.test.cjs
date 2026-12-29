const assert=require('node:assert/strict'),{test}=require('node:test');
const {harness}=require('./team-harness.cjs');
// Города, ники и километры здесь вымышленные.
const HEADERS=['Город','Страна','Ник','Км с картинки','Исправлено вручную (км)','Показывать (пусто = да)'];
const feed=h=>JSON.parse(h.ctx.doGet({parameter:{read:'mayors'}}).getContent());
function filled(rows){
  const h=harness();h.ctx.setupTeamMayors();
  if(rows.length)h.sheets.get('Мэрство').getRange(2,1,rows.length,6).setValues(rows.map(row=>[...row,'','','','','',''].slice(0,6)));
  return h;
}

test('мэрство: лист создаётся один раз и повторный запуск ничего не затирает',()=>{
  const h=harness();h.ctx.setupTeamMayors();
  const sheet=h.sheets.get('Мэрство');
  assert.deepEqual(h.plain(sheet.cells[0]),HEADERS);
  sheet.getRange(2,1,1,6).setValues([['Городок','Россия','@vymysel','5,5','7','']]);
  h.ctx.setupTeamMayors();
  assert.equal(h.sheets.get('Мэрство'),sheet);
  assert.deepEqual(h.plain(sheet.cells[1]),['Городок','Россия','@vymysel','5,5','7','']);
  sheet.getRange(1,1).setValue('Другое');
  assert.throws(()=>h.ctx.setupTeamMayors(),/заголовки/);
  assert.equal(sheet.cells[1][2],'@vymysel');
  h.state.ui=true;h.ctx.onOpen();
  assert.ok(h.state.menu.some(([,handler])=>handler==='setupTeamMayors'));
});

test('мэрство: наружу идут только город, страна, итоговые километры и номер строки — без ников',()=>{
  const h=filled([['Городок','Россия','@vymysel_one','5,5','',''],
    ['Второй Посад','Россия','Тайный Бегун',12,'13.4','да'],
    ['Столица','Россия','pseudonym','','',''],
    ['Скрытый','Россия','hidden_nick','3','','НЕТ'],
    ['','','','','','']]);
  const reply=feed(h);
  assert.equal(reply.ok,true);assert.equal(reply.feed,'mayors-v1');
  assert.deepEqual(reply.mayors,[{row:2,city:'Городок',country:'Россия',km:5.5},
    {row:3,city:'Второй Посад',country:'Россия',km:13.4},{row:4,city:'Столица',country:'Россия'}]);
  assert.deepEqual(reply.errors,[]);
  assert.doesNotMatch(JSON.stringify(reply),/vymysel|Тайный|pseudonym|hidden_nick|Скрытый/);
});

test('мэрство: непонятные значения называются с номером строки, верные строки остаются',()=>{
  const h=filled([['Городок','Россия','a1','пять','',''],
    ['Посад','Россия','a2','4','сорок',''],
    ['Слобода','Россия','a3','4','','может'],
    ['','Россия','a4','4','',''],
    ['Хутор','','a5','4','',''],
    ['Выселки','Россия','a6','не число','8',''],
    ['Заимка','Россия','a7',new Date('2027-05-10T00:00:00Z'),'','']]);
  const reply=feed(h);
  assert.deepEqual(reply.errors,[{row:2,problem:'km',city:'Городок'},{row:3,problem:'km',city:'Посад'},
    {row:4,problem:'show',city:'Слобода'},{row:5,problem:'city'},{row:6,problem:'country',city:'Хутор'},
    {row:8,problem:'km',city:'Заимка'}]);
  assert.deepEqual(reply.mayors,[{row:7,city:'Выселки',country:'Россия',km:8}]);
});

test('мэрство: ник, попавший в колонку города или страны, не отдаётся',()=>{
  const h=filled([['@handle','Россия','x','1','',''],
    ['latin_nick','Россия','','1','',''],
    ['Тайный Бегун','Россия','Тайный бегун','1','',''],
    ['Городок','Тайный Бегун','','1','',''],
    ['Посад','@other','','1','','']]);
  const reply=feed(h);
  assert.deepEqual(reply.mayors,[]);
  assert.equal(reply.errors.length,5);
  assert.doesNotMatch(JSON.stringify(reply),/handle|latin_nick|Тайный|other/);
});

test('мэрство: без листа, с чужими заголовками и пустым листом — явный признак, не список',()=>{
  const h=harness();
  assert.deepEqual([feed(h).feed,feed(h).problem,feed(h).mayors],['mayors-v1','no_sheet',undefined]);
  h.ctx.setupTeamMayors();
  assert.deepEqual([feed(h).mayors,feed(h).errors,feed(h).problem],[[],[],undefined]);
  h.sheets.get('Мэрство').getRange(1,3).setValue('Имя');
  assert.equal(feed(h).problem,'bad_headers');
});

test('мэрство: чтение не берёт блокировку, ничего не пишет и не меняет обычный doGet',()=>{
  const h=filled([['Городок','Россия','n','1','','']]);
  const before=JSON.stringify(h.props);
  h.state.busy=true;h.state.calls.length=0;
  assert.equal(feed(h).mayors.length,1);
  assert.deepEqual(h.state.calls.filter(c=>/^set|flush/.test(c.method)),[]);
  assert.equal(JSON.stringify(h.props),before);
  h.state.busy=false;
  const plain=h.read(),pilot=JSON.parse(h.ctx.doGet({parameter:{read:'pilot'}}).getContent());
  for(const reply of [plain,pilot]){
    assert.equal(reply.ok,true);assert.ok(reply.races);assert.equal(reply.feed,undefined);assert.equal(reply.mayors,undefined);
  }
  assert.equal(h.post(h.make(h.add(1))).ok,true);
});
