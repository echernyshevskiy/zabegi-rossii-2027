// Интерфейс общих отметок и явного переноса с устройства.
function teamOperation(raceId,distanceId=null) {
  return teamReadState.operations?.find(op=>op.mark.raceId===raceId&&op.mark.distanceId===distanceId);
}
function renderTeamSaveButton(button,race) {
  const distanceId=button.dataset.option?Number(button.dataset.option.slice(9)):null;
  if (teamReadState.awaiting) {
    button.setAttribute('aria-disabled','false');button.title='Отметки станут общими после одобрения владельцем';
    button.setAttribute('aria-label',button.getAttribute('aria-label')+' · Отметки станут общими после одобрения владельцем');return;
  }
  const operation=teamOperation(race.id,distanceId);
  const blocked=!teamReadState.hasKey||teamReadState.proposalBusy||teamReadState.phase==='unavailable'||operation?.status==='error';
  button.setAttribute('aria-disabled',String(Boolean(blocked)));
  button.classList.toggle('is-saving',Boolean(operation&&operation.status!=='error'));
  button.classList.toggle('save-error',operation?.status==='error');
  if (operation) button.title=operation.message;
  if (Boolean(operation&&operation.status!=='error')) button.setAttribute('aria-label',button.getAttribute('aria-label')+' · Сохраняется');
}
function toggleTeamSaved(race,option) {
  if (teamOperation(race.id,option?.id??null)?.status==='error') return;
  if (teamReadState.phase==='unavailable'||teamReadState.proposalBusy) {
    get('save-notice').textContent='Не удалось сохранить. Общие отметки ещё не загрузились.';
    return;
  }
  const entry=activeSavedRaces().get(String(race.id));
  const selected=option?entry?.bought.has(optionKey(option)):entry?.want;
  return teamReader.write({raceId:race.id,kind:option?'купил':'хочу',distanceId:option?.id??null,state:selected?'снять':'поставить'});
}
function teamWriteFeedback(raceId=null) {
  const section=make('div',{class:'team-write-feedback'});
  for (const operation of teamReadState.operations||[]) {
    if (raceId!==null&&operation.mark.raceId!==raceId) continue;
    const race=races.find(race=>race.id===operation.mark.raceId);
    const option=race?.detail?.slots?.find(slot=>slot.id===operation.mark.distanceId);
    const line=make('p',{},[race?.name,option?optionLabel(option):'Хочу',operation.message].filter(Boolean).join(' · '));
    if (operation.status==='error') {
      const retry=make('button',{type:'button',class:'plain-button',
        id:'team-write-retry-'+(raceId===null?'header':'race')+'-'+operation.mark.raceId+'-'+(operation.mark.distanceId??'want')},'Повторить');
      retry.disabled=teamReadState.proposalBusy||teamReadState.phase!=='ready'||Boolean(teamTransfer?.state().busy);
      retry.onclick=()=>teamReader.write(operation.mark,{retry:true});
      line.append(' ',retry);
    }
    section.append(line);
  }
  return section;
}
function renderTeamTransfer() {
  if (!teamConfig) return;
  const panel=get('team-transfer'),id=teamReadState.memberId;
  if (teamTransfer&&transferMember!==id) {teamTransfer.cancel();teamTransfer=null;}
  if (!teamReadState.hasKey||id===null||id===undefined) {panel.hidden=true;return;}
  if (teamReadState.awaiting) {teamTransfer?.cancel();teamTransfer=null;transferMember=null;panel.hidden=true;return;}
  if (!teamTransfer&&teamReadState.snapshot?.writable) {
    const months=missingSavedArchiveMonths();
    if (months.length) {
      panel.hidden=false;
      const failed=months.filter(month=>archiveLoads.get(month)?.state==='failed');
      panel.replaceChildren(make('p',{role:'status'},failed.length?
        'Не удалось загрузить прошедшие забеги для переноса отметок.':'Загружаем прошедшие забеги для переноса отметок…'));
      if (failed.length) {
        const retry=make('button',{type:'button',class:'plain-button'},'Повторить');
        retry.onclick=()=>{
          for (const month of failed) archiveLoads.delete(month);
          renderTeamTransfer();
        };
        panel.append(retry);
      } else {
        const requests=months.map(loadArchiveMonth);
        const pending=panel.archiveRequests;
        if (!pending||pending.length!==requests.length||requests.some((request,index)=>request!==pending[index])) {
          panel.archiveRequests=requests;
          Promise.all(requests).then(()=>{
            panel.archiveRequests=null;
            renderTeamTransfer();
          });
        }
      }
      return;
    }
    transferMember=id;
    teamTransfer=TeamTransfer.create({storage:teamStorage,memberId:id,records:savedRaces,races,client:teamReader,
      persist:records=>{try {return ShortlistStorage.write(localStorage,records);} catch {return false;}},
      onChange:()=>{renderTeamTransfer();refresh();}});
  }
  const state=teamTransfer?.state();
  panel.hidden=!state||(!state.items.length&&!state.unknown.length)||state.decision==='declined';
  if (panel.hidden) return;
  panel.replaceChildren();
  if (state.decision==='done') {
    panel.append(make('p',{},'Локальные отметки перенесены в таблицу.'));
  } else {
    panel.append(make('h2',{},'Перенести отметки с этого устройства?'),
      make('p',{},'В таблицу участника «'+(teamReadState.me?.nick||'')+'» будут добавлены только перечисленные отметки. Уже сохранённые в таблице останутся.'));
    const list=make('ul');
    for (const mark of state.items.slice(state.index)) {
      const race=races.find(race=>race.id===mark.raceId),slot=race?.detail?.slots?.find(slot=>slot.id===mark.distanceId);
      list.append(make('li',{},race.name+' · '+(slot?'Купил слот · '+optionLabel(slot):'Хочу')));
    }
    panel.append(list);
    if (state.items.length) {
      const accept=make('button',{type:'button',class:'plain-button'},state.busy?'Переносится…':state.message?'Продолжить перенос':'Перенести в таблицу');
      accept.disabled=state.busy||teamReadState.writing||teamReadState.phase!=='ready';
      accept.onclick=()=>teamTransfer.run();
      panel.append(accept);
    }
    const decline=make('button',{type:'button',class:'plain-button'},'Оставить на устройстве');
    decline.disabled=state.busy;
    decline.onclick=()=>teamTransfer.dismiss();panel.append(decline);
    if (state.busy) panel.append(make('p',{},'Сохранено '+state.index+' из '+state.items.length+'.'));
    if (state.message) panel.append(make('p',{role:'status'},state.message));
  }
  if (state.unknown.length) panel.append(make('p',{},'Не удалось сопоставить '+state.unknown.length+' старых отметок с текущим каталогом. Они останутся на устройстве.'));
  if (!state.persistent) panel.append(make('p',{},'Браузер не разрешил сохранить результат переноса на устройстве. Локальная копия может появиться снова после перезагрузки.'));
}
// Длинный ник может перенестись после «_», «.» или «-»: целиком он уходил на новую строку и оставлял пустое место.
function nickParts(nick) {
  return nick.length<10?[nick]:nick.split(/(?<=[^_.-]{2}[_.-])(?=[^_.-]{3})/);
}
function teamGroupLine(label,group,suffix=()=>'') {
  const line=make('p',{class:'team-group'});
  line.append(make('strong',{},label));
  if (teamReadState.me&&group?.members?.length) group.members.forEach((person,index)=>{
    line.append(index?', ':': ');
    nickParts(person.nick).forEach((part,at)=>{if (at) line.append(make('wbr'));line.append(part);});
    const extra=suffix(person);
    if (extra) line.append(extra);
  });
  return line;
}
function athleteCount(n) {
  return n+' '+(n%10===1&&n%100!==11?'атлет':n%10>=2&&n%10<=4&&!(n%100>=12&&n%100<=14)?'атлета':'атлетов');
}
// Отметки команды в карточке: участникам — ники, гостям — только количества. Без отметок блок не показывается.
function teamRaceSummary(race) {
  if (!teamConfig) return null;
  if (!teamReadState.snapshot) {
    if (teamReadState.phase!=='unavailable') return null;
    return make('p',{class:'subtle team-race-summary'},'Общие отметки временно недоступны');
  }
  const activity=teamReadState.snapshot.races[String(race.id)];
  const want=activity?.want?.count||0,run=activity?.run?.count||0;
  if (!want&&!run) return null;
  const section=make('section',{class:'team-race-summary','aria-label':'Участники команды'});
  if (teamReadState.cached) section.append(make('p',{class:'subtle'},'Обновляется…'));
  const named=teamReadState.me&&(activity.want.members||activity.run.members);
  if (!named) {
    // «Хочет 1 атлет», «хотят 3 атлета»; «купил слот 1 атлет», «купили слот 5 атлетов».
    const single=n=>n%10===1&&n%100!==11;
    const text=[want?(single(want)?'хочет ':'хотят ')+athleteCount(want):'',
      run?(single(run)?'купил слот ':'купили слот ')+athleteCount(run):''].filter(Boolean).join(', ');
    section.append(make('p',{class:'team-group'},text[0].toUpperCase()+text.slice(1)));
    return section;
  }
  const bought=new Map();
  for (const [id,group] of Object.entries(activity.distances||{})) {
    const slot=race.detail?.slots?.find(slot=>String(slot.id)===id);
    for (const person of group.members||[]) bought.set(person.id,[...(bought.get(person.id)||[]),slot?optionLabel(slot):'']);
  }
  if (want) section.append(teamGroupLine('Хотят',activity.want));
  if (run) section.append(teamGroupLine('Купили слот',activity.run,person=>{
    const labels=(bought.get(person.id)||[]).filter(Boolean);
    return labels.length?' ('+labels.join(', ')+')':'';
  }));
  return section;
}
// Что сейчас на экране: копия и её время, ожидание или сбой, после которого страница пробует сама.
function teamLoadMessage(state) {
  const own=state.hasKey&&!state.me;
  if (own&&state.phase==='loading') return 'Загружаем ваши отметки…';
  if (own&&state.phase==='unavailable') return 'Не удалось загрузить ваши отметки. Скоро попробуем ещё раз.';
  if (state.snapshot&&(state.cached||state.missed>1)) return 'Показаны отметки на '+teamLoadedAt(state.loadedAt)+', обновляем…';
  return state.phase==='unavailable'?'Не удалось загрузить общие отметки. Скоро попробуем ещё раз.':'';
}
function teamLoadedAt(at) {
  const time=new Date(at),clock=time.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'});
  return time.toDateString()===new Date().toDateString()?clock:time.toLocaleDateString('ru-RU',{day:'numeric',month:'long'})+', '+clock;
}
// Всё, что строка и карточка старта берут из отметок, входа и состояния сохранения. Строка помнит, что
// она показывает: совпало — перестраивать нечего. Новое поле состояния в строке или карточке — добавить сюда.
function teamRowState(race,saved=activeSavedRaces()) {
  if (!teamConfig) return '';
  const state=teamReadState,entry=saved.get(stableKey(race));
  const operations=(state.operations||[]).filter(op=>op.mark.raceId===race.id);
  return JSON.stringify([state.hasKey,state.awaiting,state.proposalBusy,state.phase==='unavailable',state.cached,
    Boolean(state.me),Boolean(state.snapshot),state.snapshot?.races[String(race.id)],teamMarks(race),
    entry&&[entry.want,[...entry.bought],entry.previous],raceSupportPoints(race),
    operations.map(op=>[op.mark.kind,op.mark.distanceId,op.status==='error',op.message]),
    // Кнопка «Повторить» выключена, пока отметки не готовы или идёт перенос.
    operations.some(op=>op.status==='error')&&[state.phase,Boolean(teamTransfer?.state().busy)]]);
}
// Обычная отметка меняет один старт: его строка строится заново, остальные остаются на месте.
// false — нужна полная перерисовка: изменился состав списка, открыта карта или изменилось сразу много стартов.
const teamPatchLimit=30;
function patchTeamRows() {
  if (catalogMode==='map'||!visible.length) return false;
  const next=filteredRaces();
  if (next.length!==matchingWithoutMonth.length||next.some((race,index)=>race!==matchingWithoutMonth[index])) return false;
  const saved=activeSavedRaces();
  const changed=[...get('races').children].filter(item=>item.teamShown!==teamRowState(item.teamRace,saved));
  if (changed.length>teamPatchLimit) return false;
  for (const item of changed) {
    const fresh=raceRow(item.teamRace);
    // Развёрнутый список остальных дистанций не сворачивается от отметки.
    if (item.querySelector('.course-disclosure[aria-expanded="true"]')) fresh.querySelector('.course-disclosure')?.click();
    item.replaceWith(fresh);
  }
  return true;
}
function renderTeamState(state) {
  teamReadState=state;
  teamActivity=Object.fromEntries(Object.entries(state.snapshot?.races||{}).map(([id,race])=>
    [id,{want:race.want.count,run:race.run.count}]));
  const identity=get('team-identity'),status=get('team-status');
  identity.textContent=state.hasKey&&state.memberId===null&&state.phase==='loading'?'Вход…':state.me?'Привет, '+(state.me.nick.startsWith('@')?'':'@')+state.me.nick+'!'+(state.me.status==='pending'?' Ожидаем одобрения владельца.':''):state.hasKey?'Вход по персональной ссылке':'';
  get('guest-login-hint')&&(get('guest-login-hint').hidden=state.hasKey||Boolean(state.join?.found));
  get('team-account-line').hidden=!state.hasKey;
  get('team-shortlist-note').hidden=!state.awaiting;
  get('team-shortlist-note').textContent=state.awaiting?'Пока вы ожидаете одобрения, отметки сохраняются на этом устройстве. После одобрения можно перенести их в команду.':'';
  get('team-logout').hidden=!state.hasKey;
  get('team-privacy').hidden=!state.intro;
  const message=teamLoadMessage(state);
  status.textContent=[state.accessError,state.syncError,message,!state.persistent&&state.hasKey?
    'Браузер не разрешил сохранить ключ: личную ссылку нужно будет открыть заново после закрытия вкладки.':''].filter(Boolean).join(' ');
  status.hidden=!status.textContent;
  get('team-account').hidden=!state.hasKey&&!status.textContent&&!state.intro&&!state.join?.found;
  renderTeamJoinState(state);
  get('team-retry').hidden=state.phase!=='unavailable'&&!state.syncError;
  get('team-write-status').replaceChildren(teamWriteFeedback());
  if (state.hasKey&&state.phase==='unavailable') get('team-write-status').append(make('p',{},'Отмечать забеги можно будет, когда отметки загрузятся.'));
  const previous=document.activeElement;
  const restore=previous?.closest('#races')?{
    id:previous.id,race:previous.dataset.savedRace,option:previous.dataset.option
  }:null;
  if (!patchTeamRows()) refresh();
  renderTeamTransfer();
  renderProposalState(state);
  if (restore&&!previous.isConnected) {
    const target=restore.id?get(restore.id):restore.race?document.querySelector('[data-saved-race="'+restore.race+'"]'+
      (restore.option?'[data-option="'+restore.option+'"]':':not([data-option])')):null;
    (target||get('catalog-title')).focus({preventScroll:true});
  }
}
let teamReader=null;
let teamTransfer=null,transferMember=null;
if (teamConfig) {
  teamReader=teamStartup.client;
  get('team-logout').onclick=()=>teamReader.logout();
  get('team-my-link').onclick=()=>get('team-personal-link').hidden?showTeamPersonalLink():hideTeamPersonalLink({focus:true});

  get('team-link-close').onclick=()=>hideTeamPersonalLink({focus:true});
  get('team-link-copy').onclick=async()=>{
    const field=get('team-link-value'),link=field.value;
    if (!link||!teamReader.state().hasKey) return;
    try {
      if (!navigator.clipboard?.writeText) throw Error('clipboard');
      await navigator.clipboard.writeText(link);
      if (teamReader.state().hasKey&&field.value===link) get('team-link-status').textContent='Личная ссылка скопирована. Сохраните её в надёжном месте.';
    } catch {
      if (teamReader.state().hasKey&&field.value===link) {field.focus();field.select();get('team-link-status').textContent='Не удалось скопировать автоматически. Ссылка выделена — скопируйте её вручную.';}
    }
  };
  get('team-join-form').onsubmit=async event=>{
    event.preventDefault();
    if (await teamReader.join(get('team-join-nick').value,get('team-join-website').value)) get('team-join-form').reset();
    else if (!get('team-join-nick').disabled) get('team-join-nick').focus({preventScroll:true});
  };
  get('team-privacy-ok').onclick=()=>teamReader.acknowledge();
  get('team-retry').onclick=()=>teamReader.refresh();
  const teamAutoRefresh=TeamAutoRefresh.create({client:teamReader,visible:()=>!document.hidden});
  document.addEventListener('visibilitychange',()=>document.hidden?teamAutoRefresh.plan():teamAutoRefresh.wake());
  window.addEventListener('online',()=>teamAutoRefresh.wake());
  for (const name of ['pointerdown','keydown','scroll']) window.addEventListener(name,teamAutoRefresh.activity,{passive:true,capture:true});
  window.addEventListener('storage',event=>{if (event.key===TeamRead.keyName||event.key===null) teamReader.syncStorage();});
  window.addEventListener('beforeunload',event=>{
    if (teamReader.state().writing) {event.preventDefault();event.returnValue='';}
  });
  teamStartup.attach(state=>{renderTeamState(state);teamAutoRefresh.observe(state);});
  teamStartup.start();
  teamAutoRefresh.start();
}
