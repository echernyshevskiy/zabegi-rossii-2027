// Перенос запускается только кнопкой; неизвестные старые дистанции остаются локально.
const TeamTransfer=(()=>{
  const prefix='russia-races-2027-team-transfer-v1:';
  function collect(records,races) {
    const items=[],unknown=[];
    for (const [id,entry] of records) {
      const race=races.find(race=>String(race.id)===id);
      if (!race) {unknown.push(id);continue;}
      if (entry.want) items.push({raceId:race.id,kind:'хочу',distanceId:null,state:'поставить'});
      for (const token of entry.bought) {
        const slot=race.detail?.slots?.find(slot=>'distance:'+slot.id===token);
        if (slot) items.push({raceId:race.id,kind:'купил',distanceId:slot.id,state:'поставить'});
        else unknown.push(race.name+' · '+token);
      }
    }
    return {items,unknown};
  }
  function create({storage,memberId,records,races,client,onChange=()=>{},persist=()=>true}) {
    const plan=collect(records,races);
    let decision='',busy=false,index=0,message='',persistent=true,cancelled=false;
    try {decision=storage.getItem(prefix+memberId)||'';} catch {persistent=false;}
    function decide(value) {decision=value;try {storage.setItem(prefix+memberId,value);} catch {persistent=false;}}
    function state() {return {...plan,decision,busy,index,message,persistent};}
    function confirmed(mark) {
      const record=records.get(String(mark.raceId));
      if (!record) return;
      if (mark.kind==='хочу') {record.want=false;record.previous=[];}
      else record.bought.delete('distance:'+mark.distanceId);
      if (!record.want&&!record.bought.size) records.delete(String(mark.raceId));
      if (!persist(records)) persistent=false;
    }
    async function run() {
      if (busy||cancelled||decision||client.state().memberId!==memberId||client.state().writing) return;
      busy=true;message='';onChange();
      try {
        while (index<plan.items.length&&!cancelled&&client.state().memberId===memberId) {
          const mark=plan.items[index];
          const failed=client.state().operations.find(op=>op.status==='error'&&op.mark.raceId===mark.raceId&&
            op.mark.kind===mark.kind&&op.mark.distanceId===mark.distanceId);
          // Незавершённое снятие — отдельное действие, не подтверждение переноса.
          if (failed&&failed.mark.state!==mark.state) {
            if (!await client.write(failed.mark,{retry:true})) {message='Не удалось сохранить. Сначала повторите предыдущее действие.';break;}
            if (cancelled||client.state().memberId!==memberId) break;
          }
          const retry=Boolean(failed&&failed.mark.state===mark.state);
          if (!await client.write(mark,{retry})) {message='Не удалось сохранить. Перенос остановлен; неподтверждённые отметки остались на устройстве.';break;}
          if (cancelled||client.state().memberId!==memberId) break;
          if (!client.state().own.some(own=>own.raceId===mark.raceId&&own.kind===mark.kind&&own.distanceId===mark.distanceId)) {
            message='Отметка изменилась после предыдущего запроса. Локальная копия сохранена; продолжите перенос, чтобы поставить её заново.';break;
          }
          confirmed(mark);index++;onChange();
        }
        if (!cancelled&&index===plan.items.length) {decide('done');message='Перенос завершён.';}
      } finally {busy=false;onChange();}
    }
    function dismiss() {if (!busy) {decide('declined');onChange();}}
    function cancel() {cancelled=true;}
    return {state,run,dismiss,cancel};
  }
  return {prefix,collect,create};
})();
