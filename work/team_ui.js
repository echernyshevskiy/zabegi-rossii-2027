// Этот этап читает сервер; кнопки избранного по-прежнему работают локально.
function teamGroupLine(label,group) {
  const line=make('p',{class:'team-group'});
  const count=group?.count||0;
  line.append(make('strong',{},label+' ('+count+')'));
  if (teamReadState.me&&count&&group.members) line.append(': '+group.members.map(p=>p.nick).join(', '));
  return line;
}
function teamRaceSummary(race) {
  if (!teamConfig) return null;
  const section=make('section',{class:'team-race-summary','aria-label':'Участники команды'});
  if (!teamReadState.snapshot) {
    section.append(make('p',{class:'subtle'},teamReadState.phase==='unavailable'?
      'Общие отметки временно недоступны':'Загружаем общие отметки…'));
    return section;
  }
  const activity=teamReadState.snapshot.races[String(race.id)];
  section.append(teamGroupLine('Хотят',activity?.want),teamGroupLine('Купили слот',activity?.run));
  return section;
}
function teamDistanceSummary(race,option) {
  if (!teamConfig||!teamReadState.snapshot) return null;
  const group=teamReadState.snapshot.races[String(race.id)]?.distances[String(option.id)];
  const line=teamGroupLine('Купили слот',group);
  line.classList.add('team-distance-summary');
  return line;
}
function renderTeamState(state) {
  teamReadState=state;
  teamActivity=Object.fromEntries(Object.entries(state.snapshot?.races||{}).map(([id,race])=>
    [id,{want:race.want.count,run:race.run.count}]));
  const identity=get('team-identity'),status=get('team-status');
  identity.textContent=state.me?'Вы: '+state.me.nick:state.hasKey?
    (state.phase==='loading'?'Проверяем личную ссылку…':'Вход по личной ссылке'):'Общие отметки команды';
  get('team-logout').hidden=!state.hasKey;
  get('team-privacy').hidden=!state.intro;
  const message=state.phase==='unavailable'?'Общие отметки временно недоступны':
    state.phase==='loading'?'Обновляем общие отметки…':state.me?'Ники видны участникам команды.':'Посетителям без личной ссылки видны только количества.';
  status.textContent=[state.accessError,message,!state.persistent&&state.hasKey?
    'Браузер не разрешил сохранить ключ: личную ссылку нужно будет открыть заново после закрытия вкладки.':''].filter(Boolean).join(' ');
  get('team-retry').hidden=state.phase!=='unavailable';
  const previous=document.activeElement;
  const restore=previous?.closest('#races')?{
    id:previous.id,race:previous.dataset.savedRace,option:previous.dataset.option
  }:null;
  refresh();
  if (restore&&!previous.isConnected) {
    const target=restore.id?get(restore.id):restore.race?document.querySelector('[data-saved-race="'+restore.race+'"]'+
      (restore.option?'[data-option="'+restore.option+'"]':':not([data-option])')):null;
    (target||get('catalog-title')).focus({preventScroll:true});
  }
}
let teamReader=null;
if (teamConfig) {
  let storage;
  try {storage=localStorage;} catch {storage={getItem(){throw Error('storage');},setItem(){throw Error('storage');},removeItem(){throw Error('storage');}};}
  teamReader=TeamRead.create({endpoint:teamConfig.endpoint,storage,location,history,
    fetch:(...args)=>fetch(...args),onChange:renderTeamState});
  get('team-logout').onclick=()=>teamReader.logout();
  get('team-privacy-ok').onclick=()=>teamReader.acknowledge();
  get('team-retry').onclick=()=>teamReader.refresh();
  document.addEventListener('visibilitychange',()=>{if (!document.hidden) teamReader.refresh();});
  teamReader.refresh();
}
