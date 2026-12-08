const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const r=path.resolve(__dirname,'../..');const ctx=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(r,'team/apps_script/FastCodec.gs'),'utf8'),ctx);
const codec=ctx.TeamFastCodec;
const ids=JSON.parse(fs.readFileSync(path.join(r,'work/distance_ids.json'),'utf8')).races;
const marks=Object.entries(ids).flatMap(([rid,ds])=>[{raceId:Number(rid),kind:'хочу',distanceId:null},...ds.map(d=>({raceId:Number(rid),kind:'купил',distanceId:d}))]);
marks.sort((a,b)=>((b.raceId>=128?1:0)+(b.distanceId>=128?1:0))-((a.raceId>=128?1:0)+(a.distanceId>=128?1:0))||b.raceId-a.raceId);
const report={participants:90,marksLimit:150,valueLimitBytes:codec.maxValue,storeLimitBytes:codec.storeLimit,hardLimitBytes:codec.hardLimit,warningBytes:codec.storeLimit*0.7,
  note:'Sizes include Base64, CRC, counters, property names; reserve 20000 bytes for settings/cache versions and owner status. Pending logs are separate scenarios, not retained receipt history.',profiles:[]};
for(const n of [40,150]) for(const backlog of [0,60,180]) {
  const props={};let largest=0;
  for(let id=1;id<=90;id++) {
    const selected=marks.slice(0,n).map((m,i)=>({...m,participantId:id,updatedAt:1796750400000-i*871237}));
    const logs=Array.from({length:backlog},(_,i)=>({...selected[i%n],requestId:`12345678-1234-4234-8234-${i.toString(16).padStart(12,'0')}`,at:1796750400000-i*1000,state:i%2?'снять':'поставить',changed:true,validation:'по каталогу'}));
    const encoded=codec.encode({rev:10000,archive:10000,marks:selected,logs});
    assert.equal(codec.decode(encoded,id).marks.length,n);assert.equal(codec.decode(encoded,id).logs.length,backlog);
    largest=Math.max(largest,encoded.length);props['TEAM_FAST_P_'+id]=encoded;
  }
  const stateBytes=codec.usage(props),total=stateBytes+20000;
  report.profiles.push({marksPerParticipant:n,pendingLogsPerParticipant:backlog,maxValueBytes:largest,stateBytes,totalWithReserveBytes:total,percent:Math.round(total/codec.storeLimit*10000)/100,below70:total<report.warningBytes,fitsHardLimit:total<=codec.hardLimit});
}
// Даже произвольные safe-integer ID и даты у 150 отметок без журнала меньше одного значения.
const worst=Array.from({length:150},(_,i)=>({raceId:Number.MAX_SAFE_INTEGER-i,kind:'купил',distanceId:Number.MAX_SAFE_INTEGER-i,updatedAt:8640000000000000-i}));
report.worst150SafeIntegerIdsBytes=codec.encode({rev:Number.MAX_SAFE_INTEGER,archive:Number.MAX_SAFE_INTEGER,marks:worst,logs:[]}).length;
assert.ok(report.worst150SafeIntegerIdsBytes<codec.maxValue);
assert.ok(report.profiles.find(p=>p.marksPerParticipant===150&&p.pendingLogsPerParticipant===60).fitsHardLimit);
if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));
