import React,{useState} from 'react'
import {runFeeBenchmark,type FeeBenchmark} from '../../services/admin'

type Routing = {
  providers:Record<string,{eligible:boolean;cooling_down:boolean;remaining_requests:number}>
  shared?:{orders:Record<string,string[]>}|null
}

export default function FeeBenchmarks({routing}:{routing:Routing}){
  const [role,setRole]=useState('client')
  const [language,setLanguage]=useState('English')
  const [provider,setProvider]=useState('builtin')
  const [results,setResults]=useState<FeeBenchmark[]>([])
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const options=['builtin',...(routing.shared?.orders[role]||[]).filter(name=>{
    const state=routing.providers[name]
    return state?.eligible&&!state.cooling_down&&state.remaining_requests>0
  })]
  const candidate=options.includes(provider)?provider:'builtin'

  async function run(){
    if(busy)return
    setBusy(true);setError('')
    try{
      const result=await runFeeBenchmark(candidate,role,language)
      setResults(current=>[result,...current].slice(0,12))
    }catch{setError('The check could not finish. Refresh routing status to see provider availability.')}
    finally{setBusy(false)}
  }
  return <details><summary>Compare fee answers</summary>
    <p>Expected assistance fee: ₹73. Compare the wording and language of each answer. Each external check uses one request.</p>
    <fieldset disabled={busy}><legend>Fee check</legend>
      <label>Role <select value={role} onChange={e=>setRole(e.target.value)}><option value="client">Client</option><option value="admin">Admin</option></select></label>{' '}
      <label>Provider <select value={candidate} onChange={e=>setProvider(e.target.value)}>{options.map(name=><option key={name} value={name}>{name==='builtin'?'POSP local':name}</option>)}</select></label>{' '}
      <label>Answer language <select value={language} onChange={e=>setLanguage(e.target.value)}>{['English','Hindi','Telugu'].map(name=><option key={name}>{name}</option>)}</select></label>{' '}
      <button type="button" onClick={run}>{busy?'Running check…':'Run fee check'}</button>
    </fieldset>
    {error&&<p role="alert">{error}</p>}
    <ul aria-live="polite">{results.map((row,index)=><li key={index}><strong>{row.model}</strong> · {row.role} · {row.language} · {row.elapsed_ms} ms<p>{row.answer}</p></li>)}</ul>
  </details>
}
