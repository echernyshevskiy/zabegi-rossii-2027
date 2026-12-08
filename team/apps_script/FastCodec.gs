// Чистый двоичный формат без Google API. Base64 + CRC32; ключей и ников здесь нет.
var TeamFastCodec = (function () {
  const alphabet='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  const maxMarks=150,maxValue=8800,storeLimit=500000,hardLimit=480000;
  const valid=n=>Number.isSafeInteger(n)&&n>=0;
  function fail(code) {const e=new Error(code);e.code=code;throw e;}
  function bytes(text) {let n=0;for(const c of String(text)){const x=c.codePointAt(0);n+=x<128?1:x<2048?2:x<65536?3:4;}return n;}
  function crc(data) {let n=0xffffffff;for(const b of data){n^=b;for(let i=0;i<8;i++)n=(n>>>1)^((n&1)?0xedb88320:0);}return (n^0xffffffff)>>>0;}
  function base64(data) {
    let out='';for(let i=0;i<data.length;i+=3){const a=data[i],b=data[i+1],c=data[i+2];
      out+=alphabet[a>>2]+alphabet[((a&3)<<4)|((b||0)>>4)]+(b===undefined?'=':alphabet[((b&15)<<2)|((c||0)>>6)])+(c===undefined?'=':alphabet[c&63]);}return out;
  }
  function unbase64(text) {
    if(typeof text!=='string'||text.length>maxValue||!text.length||text.length%4||!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(text))fail('storage_unavailable');
    const out=[];for(let i=0;i<text.length;i+=4){const a=alphabet.indexOf(text[i]),b=alphabet.indexOf(text[i+1]),c=alphabet.indexOf(text[i+2]),d=alphabet.indexOf(text[i+3]);
      out.push((a<<2)|(b>>4));if(c>=0)out.push(((b&15)<<4)|(c>>2));if(d>=0)out.push(((c&3)<<6)|d);}
    if(base64(out)!==text)fail('storage_unavailable');return out;
  }
  function encode(record) {
    const out=[70,83,1];
    function uint(n){if(!valid(n))fail('storage_unavailable');do{const digit=n%128;n=Math.floor(n/128);out.push(digit+(n?128:0));}while(n);}
    function mark(m){if(!Number.isSafeInteger(m.raceId)||m.raceId<1||!['хочу','купил'].includes(m.kind)||
      (m.kind==='купил'?!(Number.isSafeInteger(m.distanceId)&&m.distanceId>0):m.distanceId!==null))fail('storage_unavailable');
      uint(m.raceId);uint(m.kind==='хочу'?0:m.distanceId);uint(m.updatedAt===undefined?m.at:m.updatedAt);}
    if(record.marks.length>maxMarks)fail('mark_limit');
    uint(record.rev);uint(record.archive);uint(record.peak||0);uint(record.marks.length);uint(record.logs.length);
    const identities=new Set();for(const m of record.marks){const key=m.raceId+':'+m.kind+':'+m.distanceId;if(identities.has(key))fail('storage_unavailable');identities.add(key);mark(m);}
    for(const e of record.logs){
      if(typeof e.requestId!=='string'||!/^[a-zA-Z0-9-]{16,80}$/.test(e.requestId))fail('storage_unavailable');
      if(/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(e.requestId)){
        out.push(0);const hex=e.requestId.replaceAll('-','');for(let i=0;i<32;i+=2)out.push(parseInt(hex.slice(i,i+2),16));
      }else{out.push(e.requestId.length);for(const c of e.requestId)out.push(c.charCodeAt(0));}
      mark({...e,updatedAt:e.at});if(!['поставить','снять'].includes(e.state)||!['по каталогу','по формату'].includes(e.validation))fail('storage_unavailable');
      out.push((e.state==='поставить'?1:0)+(e.changed?2:0)+(e.validation==='по каталогу'?4:0));
    }
    const checksum=crc(out);for(let i=0;i<4;i++)out.push((checksum>>>(8*i))&255);
    const result=base64(out);if(result.length>maxValue)fail('fast_backlog');return result;
  }
  function decode(text,participantId) {
    const all=unbase64(text);if(all.length<11)fail('storage_unavailable');
    const data=all.slice(0,-4),tail=all.slice(-4);let sum=0;for(let i=0;i<4;i++)sum+=tail[i]*2**(8*i);
    if(crc(data)!==sum||data[0]!==70||data[1]!==83||data[2]!==1)fail('storage_unavailable');
    let at=3;function byte(){if(at>=data.length)fail('storage_unavailable');return data[at++];}
    function uint(){let n=0,mult=1;for(let i=0;i<8;i++){const b=byte();n+=(b&127)*mult;if(!valid(n))fail('storage_unavailable');if(b<128){if(i&&b===0)fail('storage_unavailable');return n;}mult*=128;}fail('storage_unavailable');}
    function mark(){const raceId=uint(),distance=uint(),updatedAt=uint();if(!raceId||updatedAt>8640000000000000)fail('storage_unavailable');return {raceId,participantId,kind:distance?'купил':'хочу',distanceId:distance||null,updatedAt};}
    const record={rev:uint(),archive:uint(),peak:uint(),marks:[],logs:[]},count=uint(),logs=uint();
    if(count>maxMarks||logs>Math.floor(data.length/20))fail('storage_unavailable');
    for(let i=0;i<count;i++)record.marks.push(mark());
    for(let i=0;i<logs;i++){
      const length=byte();let requestId='';if(length===0){let hex='';for(let j=0;j<16;j++)hex+=byte().toString(16).padStart(2,'0');requestId=[hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-');}
      else{if(length<16||length>80)fail('storage_unavailable');for(let j=0;j<length;j++)requestId+=String.fromCharCode(byte());}
      const m=mark(),flags=byte();if(flags>7||!/^[a-zA-Z0-9-]{16,80}$/.test(requestId))fail('storage_unavailable');
      const entry={raceId:m.raceId,participantId,kind:m.kind,distanceId:m.distanceId,at:m.updatedAt,requestId,
        state:flags&1?'поставить':'снять',changed:Boolean(flags&2),validation:flags&4?'по каталогу':'по формату',status:'готово'};
      entry.fingerprint=JSON.stringify([entry.raceId,entry.kind,entry.distanceId,entry.state]);record.logs.push(entry);
    }
    if(at!==data.length)fail('storage_unavailable');
    // Проверка идентичностей и канонического кодирования, не обращение к сервису.
    if(encode(record)!==text)fail('storage_unavailable');return record;
  }
  function usage(properties) {return Object.entries(properties).reduce((sum,[k,v])=>sum+bytes(k)+bytes(v),0);}
  return {encode,decode,bytes,usage,maxMarks,maxValue,storeLimit,hardLimit};
})();
