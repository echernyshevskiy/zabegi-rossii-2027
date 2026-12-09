let teamWake=null;
if(teamConfig) {
  let storage;try{storage=localStorage;}catch{storage={getItem(){throw Error();},setItem(){throw Error();}};}
  const parts=location.hash.replace(/^#/,'').split(/[&?]/);
  const disabled=TeamDiagnostics.enabled(location.hash)&&parts.includes('nowake');
  const authorized=()=>{
    try {
      const links=location.hash.replace(/^#/,'').split(/[&?]/).filter(p=>p.startsWith('key='));
      return links.length?links.length===1&&/^[a-f0-9]{64}$/.test(decodeURIComponent(links[0].slice(4))):
        /^[a-f0-9]{64}$/.test(storage.getItem(TeamRead.keyName)||'');
    }catch{return false;}
  };
  teamWake=TeamWake.create({endpoint:teamConfig.endpoint,storage,fetch:(...args)=>fetch(...args),
    authorized,locks:navigator.locks,disabled});
  window.addEventListener('hashchange',()=>{
    const current=TeamDiagnostics.enabled(location.hash)&&location.hash.replace(/^#/,'').split(/[&?]/).includes('nowake');
    if(current!==disabled)location.reload();
  });
  void teamWake.touch();
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)void teamWake.touch();});
}
