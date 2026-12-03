import React,{useEffect,useRef,useState} from 'react'
import {streamAiBenchmark} from '../../services/admin'

type StreamRouting = {
  providers: {groq?: {eligible:boolean;cooling_down:boolean;remaining_requests:number}}
  shared?: {orders:Record<string,string[]>}|null
}

export default function FreeStreamCheck({routing}:{routing:StreamRouting}){
  const [provider,setProvider]=useState('builtin')
  const [role,setRole]=useState('admin')
  const groq=routing.providers.groq
  const eligible=groq?.eligible && !groq.cooling_down && groq.remaining_requests>0 &&
    routing.shared?.orders[role]?.includes('groq')
  const selected=eligible?provider:'builtin'
  const [language,setLanguage]=useState('English')
  const [output,setOutput]=useState('')
  const [status,setStatus]=useState('')
  const [busy,setBusy]=useState(false)
  const active=useRef<AbortController|null>(null)
  useEffect(()=>()=>active.current?.abort(),[])
  async function run(){
    if(active.current) return
    const controller=new AbortController()
    active.current=controller
    setOutput('');setBusy(true);setStatus('Waiting for the provider…')
    const timer=window.setTimeout(()=>controller.abort(),20000)
    try{
      await streamAiBenchmark(role,language,piece=>setOutput(prev=>prev+piece),controller.signal,selected)
      setStatus('Stream complete.')
    }catch(error){
      setOutput('')
      setStatus(controller.signal.aborted?'Stream stopped.':error instanceof Error?error.message:'Stream unavailable.')
    }finally{
      window.clearTimeout(timer)
      active.current=null
      setBusy(false)
    }
  }
  return <details><summary>Test answer streaming</summary>
    <label>Streaming provider <select value={selected} disabled={busy} onChange={e=>setProvider(e.target.value)}>
      <option value="builtin">POSP local</option><option value="groq" disabled={!eligible}>Groq</option>
    </select></label>
    <p>{selected==='builtin'?'Checks delivery of a local ₹73 fee answer.':'Uses one request from the verified free Groq allowance.'}</p>
    <label>Model role <select aria-label="Model role" value={role} disabled={busy} onChange={e=>{setRole(e.target.value);setProvider('builtin')}}>
      <option value="client">Client configuration</option><option value="admin">Admin configuration</option>
    </select></label>{' '}
    <label>Language <select aria-label="Language" value={language} disabled={busy} onChange={e=>setLanguage(e.target.value)}>
      {['English','Hindi','Telugu'].map(name=><option key={name}>{name}</option>)}
    </select></label>{' '}
    <button type="button" disabled={busy} onClick={run}>Run streaming check</button>
    {busy&&<button type="button" onClick={()=>active.current?.abort()}>Stop</button>}
    <p role="status">{status}</p>
    {output&&<p>{output}</p>}
  </details>
}
