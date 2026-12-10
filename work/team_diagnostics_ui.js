// Панель существует только при отдельном флаге diag во фрагменте адреса.
if (teamDiagnostics) {
  const panel=make('section',{id:'team-diag',class:'team-diag','aria-labelledby':'team-diag-title'});
  const title=make('h2',{id:'team-diag-title'},'Замеры скорости');
  const description=make('p',{},'Вход измеряется от начала загрузки страницы до свежего подтверждения сервера, отметка — от нажатия до подтверждения. Копируются только числа и тип устройства.');
  const guide=make('p',{},'Для первого входа закройте календарь на всех устройствах минимум на 15 минут, затем откройте снова и отметьте строку «После простоя». Соберите по 5 замеров. Для сравнения без пробуждения откройте #diag&nowake. Контроль входа после отрисовки — #diag&lateentry. Фазы загрузки и входа включены в копируемый отчёт. Столбец «Пробуждение» показывает состояние перед действием и после ответа; «В процессе» не означает, что сервер уже проснулся. «−1» означает отсутствие замера.');
  const actions=make('div',{class:'team-diag-actions'});
  const stageLabel=make('label',{},'Серия '),stage=make('select',{'aria-label':'Серия замеров'});
  stage.append(make('option',{value:'0'},'До'),make('option',{value:'1'},'После'));stageLabel.append(stage);
  const reload=make('button',{type:'button',class:'plain-button'},'Повторить вход');
  reload.onclick=()=>location.reload();
  const copy=make('button',{type:'button',class:'plain-button'},'Скопировать');
  const clear=make('button',{type:'button',class:'plain-button'},'Очистить замеры');
  actions.append(stageLabel,reload,copy,clear);
  const notice=make('p',{role:'status',class:'team-diag-notice'});
  const scroller=make('div',{class:'team-diag-scroll',tabindex:'0','aria-label':'Таблица замеров, прокручивается по горизонтали'});
  const table=make('table'),caption=make('caption',{},'Время в миллисекундах. Входы и отметки; неудачные запросы тоже сохраняются.');
  const head=make('thead'),header=make('tr');
  for (const label of ['Замер','Действие','Всего, мс','Скрипт, мс','Серия','После простоя','Результат','Блокировка, мс','Пробуждение']) header.append(make('th',{scope:'col'},label));
  head.append(header);const body=make('tbody');table.append(caption,head,body);scroller.append(table);
  const fallback=make('textarea',{readonly:'',hidden:'','aria-label':'Отчёт для ручного копирования',rows:'6'});
  const render=state=>{
    stage.value=String(state.stage);body.replaceChildren();
    for (const [index,row] of state.rows.entries()) {
      const tr=make('tr');
      const action=row.action===1?'Вход':(row.action===2?'Поставить ':'Снять ')+(row.kind===1?'«Хочу»':'«Купил слот»');
      for (const value of [index+1,action,row.ms,row.serverMs<0?'—':row.serverMs,row.stage===0?'До':'После']) tr.append(make('td',{},String(value)));
      const cold=make('td');
      if (row.action===1) {
        const input=make('input',{type:'checkbox','aria-label':'Вход '+(index+1)+' после простоя не меньше 15 минут'});
        input.checked=Boolean(row.cold);input.onchange=()=>teamDiagnostics.setCold(index,input.checked);cold.append(input);
      } else cold.textContent='—';
      tr.append(cold);
      for (const value of [row.result===1?'Подтверждено':row.result===2?'Прервано':'Ошибка',row.lockWaitMs<0?'—':row.lockWaitMs]) tr.append(make('td',{},String(value)));
      const wakeLabels={'-1':'Нет данных',0:'Нет',1:'Подтверждено',2:'В процессе',3:'Не удалось',4:'Выключено'};
      tr.append(make('td',{},row.wakeBefore===row.wakeAfter?wakeLabels[row.wakeBefore]:
        wakeLabels[row.wakeBefore]+' → '+wakeLabels[row.wakeAfter]));
      body.append(tr);
    }
    if (!state.rows.length) {const tr=make('tr');tr.append(make('td',{colspan:'9'},'Замеров пока нет. Войдите по тестовой ссылке и поставьте или снимите отметку.'));body.append(tr);}
    copy.disabled=!state.rows.length;clear.disabled=!state.rows.length;
    notice.textContent=state.persistent?'Сохраняются последние 200 замеров на этом устройстве.':'Браузер не сохраняет замеры между загрузками. Скопируйте отчёт перед закрытием страницы.';
    if (!fallback.hidden) fallback.value=teamDiagnostics.exportText();
  };
  teamDiagRender=render;
  stage.onchange=()=>teamDiagnostics.setStage(Number(stage.value));
  clear.onclick=()=>{teamDiagnostics.clear();fallback.hidden=true;fallback.value='';};
  copy.onclick=async()=>{
    const text=teamDiagnostics.exportText();
    try {await navigator.clipboard.writeText(text);notice.textContent='Отчёт скопирован.';fallback.hidden=true;fallback.value='';}
    catch {fallback.value=text;fallback.hidden=false;fallback.focus();fallback.select();notice.textContent='Не удалось скопировать автоматически. Выделите и скопируйте отчёт из поля ниже.';}
  };
  panel.append(title,description,guide,actions,notice,scroller,fallback);
  document.querySelector('main').prepend(panel);render(teamDiagnostics.state());
}

// В режиме замеров обычный якорь не должен выключать diag и перезагружать страницу.
if (teamDiagnostics) get('back-to-filters').addEventListener('click',event=>{
  if (event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey) return;
  event.preventDefault();
  const targetHash=TeamDiagnostics.withAnchor(location.hash,'filters');
  if (location.hash!==targetHash) history.pushState(null,'',targetHash);
  get('filters').scrollIntoView({block:'start'});
});

// Добавление/удаление #diag в адресной строке может быть навигацией без загрузки документа.
const teamDiagnosticMode=teamConfig?TeamDiagnostics.mode(location.hash):0;
window.addEventListener('hashchange',()=>{
  if (teamDiagnosticMode!==(teamConfig?TeamDiagnostics.mode(location.hash):0)) location.reload();
});
