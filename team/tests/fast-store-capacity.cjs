// Расчёт ёмкости кандидата, а не код рабочего хранилища. Без сети и личных данных.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),zlib=require('node:zlib');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'../..');
const registry=JSON.parse(fs.readFileSync(path.join(root,'work/distance_ids.json'),'utf8')).races;
const allMarks=Object.entries(registry).flatMap(([race,distances])=>[[Number(race),0,0],...distances.map(id=>[Number(race),1,id])]);
const now=1796750400000;
const report={candidate:'JSON tuples per participant, gzip, base64',races:Object.keys(registry).length,
  registeredDistances:Object.values(registry).reduce((sum,ids)=>sum+ids.length,0),possibleMarksPerParticipant:allMarks.length,
  testedParticipants:90,propertyLimitBytes:9*1024,storeLimitBytes:500*1024,
  note:'Synthetic upper-load model, not the current team marks. Limits exclude all unrelated script settings, summary and pending-journal overhead. This does not prove every possible binary encoding impossible.',cases:[]};
for(const markCount of [50,allMarks.length]) for(const history of [0,60,180]) {
  const samples=[];
  for(let participant=1;participant<=90;participant++) {
    const own=allMarks.slice(0,markCount).map(([race,kind,distance])=>{
      const digest=crypto.createHash('sha256').update(`${participant}:${race}:${kind}:${distance}`).digest();
      return [race,kind,distance,now-digest.readUInt32BE(0)%(365*86400000)];
    });
    const receipts=Array.from({length:history},(_,i)=>[
      crypto.createHash('sha256').update(`${participant}:${i}`).digest('hex').slice(0,32),i%allMarks.length,i%2,now-i*1000]);
    const raw=JSON.stringify({v:1,own,receipts});
    const encoded=zlib.gzipSync(raw).toString('base64');
    assert.equal(zlib.gunzipSync(Buffer.from(encoded,'base64')).toString(),raw);
    samples.push({raw:Buffer.byteLength(raw),encoded:Buffer.byteLength(encoded)});
  }
  const entry={marksPerParticipant:markCount,receiptsPerParticipant:history,
    maxRawBytesPerParticipant:Math.max(...samples.map(s=>s.raw)),maxEncodedBytesPerParticipant:Math.max(...samples.map(s=>s.encoded)),
    encodedTotal30:samples.slice(0,30).reduce((sum,s)=>sum+s.encoded,0),encodedTotal90:samples.reduce((sum,s)=>sum+s.encoded,0)};
  entry.fitsSingleProperty=entry.maxEncodedBytesPerParticipant<=report.propertyLimitBytes;
  entry.fits90Participants=entry.encodedTotal90<=report.storeLimitBytes;
  report.cases.push(entry);
}
assert.equal(report.testedParticipants,30*3);
assert.ok(report.cases.some(c=>c.marksPerParticipant===50&&c.fitsSingleProperty&&c.fits90Participants));
assert.ok(report.cases.some(c=>c.marksPerParticipant===allMarks.length&&!c.fits90Participants));
assert.ok(report.cases.some(c=>c.marksPerParticipant===allMarks.length&&c.receiptsPerParticipant===60&&!c.fitsSingleProperty));
const output=process.argv[2];if(output)fs.writeFileSync(output,JSON.stringify(report,null,2)+'\n');
console.log(JSON.stringify(report,null,2));
