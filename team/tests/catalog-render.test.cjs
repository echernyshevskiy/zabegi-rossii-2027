const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'../../work',name),'utf8');
const source=read('month_calendar.js'),html=read('report.template.html');
const typographyContext=vm.createContext({});
vm.runInContext(read('typography.js')+';globalThis.T=Typography',typographyContext);
const Typography=typographyContext.T;
function fixture(){
 const elements=new Map(),calls=[];
 const get=id=>{if(!elements.has(id))elements.set(id,{hidden:false,dataset:{},textContent:'',setAttribute(){},replaceChildren(...rows){this.rows=rows;}});return elements.get(id);};
 const context=vm.createContext({get,calls,Typography,
  drawMonths(){calls.push('months');},drawMap(){assert.equal(get('catalog-map').hidden,false);calls.push('map');},
  drawMonthGrid(){calls.push('grid');},drawMonthMatches(){return false;},drawFilterResults(){},updateArchiveFeedback(){},
  raceRow:race=>{calls.push('row:'+race.id);return race;},dayLabel:d=>d,raceCount:n=>String(n),
  monthOf:d=>Number(d.slice(5,7)),inMonth:()=>true,racesOnDay:(list,day)=>list.filter(r=>r.start===day)});
 vm.runInContext(`let catalogMode='list',calendarMonth=1,agendaDay='';
 const races=[{id:1,start:'2027-01-01'},{id:2,start:'2027-01-02'}];
 const catalogRaces=races,pastPeriod=false;
 let visible=races,matchingWithoutMonth=races;const controls={month:{value:''}},monthLocations=['в январе'];
`+
  source.slice(source.indexOf('function drawCatalog()'),source.indexOf('function showMonthRace(')),context);
 return {get,calls,run:code=>vm.runInContext(code,context)};
}
test('map view never builds hidden list rows and list view never renders hidden map or month grid',()=>{
 const f=fixture();f.run('drawCatalog()');assert.deepEqual(f.calls,['row:1','row:2']);assert.equal(f.get('catalog-content').hidden,false);assert.equal(f.get('catalog-loading').hidden,true);
 f.calls.length=0;f.run("catalogMode='map';drawCatalog()");assert.deepEqual(f.calls,['map']);assert.equal(f.get('races').rows.length,0);
 f.calls.length=0;f.run("visible=[races[1]];catalogMode='list';drawCatalog()");assert.deepEqual(f.calls,['row:2']);assert.equal(f.get('catalog-map').hidden,true);
});
test('month overview builds its grid without hidden rows; selecting a day renders only that day',()=>{
 const f=fixture();f.run("catalogMode='month';drawCatalog()");assert.deepEqual(f.calls,['months','grid']);assert.equal(f.get('catalog-rows').hidden,true);
 f.calls.length=0;f.run("agendaDay='2027-01-02';drawCatalog()");assert.deepEqual(f.calls,['months','grid','row:2']);assert.equal(f.get('catalog-rows').hidden,false);assert.equal(f.get('month-agenda').hidden,false);
});
test('the map is drawn after reveal, and subsequent refresh uses the current filtered data',()=>{
 const f=fixture();f.run("catalogMode='map';drawCatalog();visible=[];drawCatalog();catalogMode='list';drawCatalog()");
 assert.deepEqual(f.calls,['map','map']);assert.equal(f.get('races').rows.length,0);
});
test('hidden map callbacks perform no geometry, layout or selection DOM work',()=>{
 const context=vm.createContext({get:id=>{assert.equal(id,'catalog-map');return {hidden:true};}});
 vm.runInContext(html.slice(html.indexOf('function drawMarkers()'),html.indexOf('function showRace('))+
  html.slice(html.indexOf('function drawSelection()'),html.indexOf('function drawRegionStates()')),context);
 vm.runInContext('drawMarkers();drawSelection()',context);
});
test('map base initializes once and retains its existing regions on subsequent opens',()=>{
 const appended=[];const context=vm.createContext({grid:[[[1,2]]],shapes:[['A','path']],nearCountries:[['B','Б','path']],regionPaths:new Map(),
  get:id=>({append:item=>appended.push([id,item])}),svg:(tag,attrs)=>({tag,attrs}),attachPeek(){},activate(){}});
 vm.runInContext('let mapBuilt=false;'+html.slice(html.indexOf('function drawBase()'),html.indexOf('function position(')),context);
 vm.runInContext('drawBase();drawBase()',context);assert.equal(context.regionPaths.size,1);
 assert.deepEqual(appended.map(([id])=>id),['grid','countries','regions']);
});
test('map groups sit on the densest start, never overlap and each start joins the nearest group',()=>{
 const context=vm.createContext({});
 vm.runInContext(html.slice(html.indexOf('function groupPoints('),html.indexOf('function drawMarkers()')),context);
 const at=(x,y,id)=>({x,y,race:{id}});
 // Старт на 100 — самый плотный (рядом 80 и 120), он и становится значком. Старт на 130
 // дальше двух радиусов от 100 и получает свой значок; 120 ближе к нему и уходит туда.
 const points=[at(130,0,1),at(100,0,2),at(120,0,3),at(80,0,4),at(300,0,5),at(305,0,6)].map((p,index)=>({...p,index}));
 const groups=context.groupPoints(points,26);
 assert.deepEqual(JSON.parse(JSON.stringify(groups.map(g=>[g.x,g.items.map(r=>r.id)]))),[[100,[2,4]],[130,[1,3]],[300,[5,6]]]);
 for (const a of groups) for (const b of groups) if (a!==b) assert.ok(Math.hypot(a.x-b.x,a.y-b.y)>=26);
 assert.equal(context.groupPoints([],26).length,0);
});
