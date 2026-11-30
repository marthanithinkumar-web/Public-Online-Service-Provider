import React,{useEffect,useRef,useState} from 'react'
import {sendOptInSupport} from '../../services/supportStream'
import LocalNoticeReader from './LocalNoticeReader'
import axios from 'axios'
import {authHeader} from '../../services/auth'
import {apiBase} from '../../services/apiBase'

const TIMEOUT_MS=15000

export default function ClientSupportChat(){
 const [items,setItems]=useState<any[]>([]);const [message,setMessage]=useState('');const [loading,setLoading]=useState(true);const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [notice,setNotice]=useState('');const endRef=useRef<HTMLDivElement|null>(null)
 const [localMode,setLocalMode]=useState(false)
 const [aiEnabled,setAiEnabled]=useState(false)
 const [partial,setPartial]=useState('')
 const [useAi,setUseAi]=useState(false)
 const refreshRequest=useRef<AbortController|null>(null)
 const sending=useRef(false)
 const load=async()=>{
   if(refreshRequest.current||sending.current)return
   const controller=new AbortController()
   refreshRequest.current=controller
   try{
     const options={headers:authHeader(),timeout:TIMEOUT_MS,signal:controller.signal}
     const response=await axios.get(`${apiBase}/messages/mine`,options)
     if(controller.signal.aborted)return
     setLocalMode(response.data.ai_local_mode===true)
     setAiEnabled(response.data.ai_enabled===true)
     setItems(response.data.items||[])
     if(response.data.unread)await axios.post(`${apiBase}/messages/mine/read`,{},options)
   }catch{
     if(!controller.signal.aborted)setError('Private messages are temporarily unavailable. Please try again.')
   }finally{
     if(refreshRequest.current===controller)refreshRequest.current=null
     if(!controller.signal.aborted)setLoading(false)
   }
 }
 useEffect(()=>{
   void load()
   const refreshVisible=()=>{if(document.visibilityState==='visible')void load()}
   const timer=window.setInterval(refreshVisible,10000)
   document.addEventListener('visibilitychange',refreshVisible)
   return ()=>{
     window.clearInterval(timer)
     document.removeEventListener('visibilitychange',refreshVisible)
     refreshRequest.current?.abort()
     refreshRequest.current=null
   }
 },[])
 useEffect(()=>{endRef.current?.scrollIntoView({behavior:'smooth',block:'nearest'})},[items.length])
 const send=async(event:React.FormEvent)=>{
   event.preventDefault()
   const text=message.trim()
   if(!text||sending.current)return
   sending.current=true
   refreshRequest.current?.abort()
   refreshRequest.current=null
   setLoading(false)
   const consent=aiEnabled&&useAi
   setBusy(true);setError('');setNotice('');setPartial('')
   try{
     const data=consent&&localMode
       ?await sendOptInSupport(text,setPartial)
       :(await axios.post(`${apiBase}/messages/mine`,{message:text,use_ai:consent},{headers:authHeader(),timeout:60000})).data
     const additions=[data.item,...(data.ai_item?[data.ai_item]:[])]
     setItems(current=>[...current,...additions.filter(row=>!current.some(existing=>existing.id===row.id))])
     setMessage('');setUseAi(false)
     if(data.ai_error)setNotice(`Your message was saved, but POSP AI could not reply: ${data.ai_error} The service team has been notified.`)
     else if(data.ai_handoff)setNotice('Your message was sent to the service team. A human administrator may need to reply here.')
     else setNotice('POSP AI replied in this chat.')
   }catch(err:any){
     setError(err?.response?.data?.error||'Could not confirm delivery. Check the conversation before sending again.')
     sending.current=false
     await load()
   }finally{sending.current=false;setPartial('');setBusy(false)}
 }
 return <section className="dashboard-section support-chat" id="support-messages" aria-labelledby="support-chat-title">
  <div className="section-header inline"><div><span className="eyebrow">Private support</span><h2 id="support-chat-title">Message the service team</h2><p>The service team can help with your application.</p></div><button className="btn btn-secondary small" type="button" onClick={()=>{setLoading(true);setError('');load()}} disabled={loading||busy}>Refresh</button></div>
  <div className="chat-safety-note"><strong>Keep your account safe:</strong> Never send OTPs, passwords, PINs, CVV numbers or banking-login details.</div>
  <div className="chat-thread" aria-live="polite" aria-busy={busy}>
   {loading?<p className="chat-empty">Loading messages…</p>:items.length===0?<p className="chat-empty">No messages yet. Ask a question and POSP AI or the service team will reply here.</p>:items.map(item=><article key={item.id} className={`chat-bubble ${item.sender_role==='client'?'chat-client':'chat-admin'}`}><strong>{item.sender_role==='client'?'You':item.sender_role==='ai'?'POSP AI':'Service team'}</strong><p>{item.message}</p><small>{new Date(item.created_at).toLocaleString()}</small></article>)}
   {busy&&aiEnabled&&useAi&&<div className="chat-bubble chat-admin chat-ai-pending" role="status" aria-live="polite"><strong>POSP AI</strong><p>{partial||'Reading your message and preparing a reply…'}</p><span className="chat-typing-dots" aria-hidden="true"><i/><i/><i/></span></div>}
   <div ref={endRef}/>
  </div>
  {error&&<p className="info" role="alert">{error}</p>}
  {notice&&<p className="info" role="status">{notice}</p>}
  {aiEnabled&&<LocalNoticeReader/>}
  <form className="chat-composer" onSubmit={send}>{aiEnabled&&<label><input type="checkbox" checked={useAi} disabled={busy} onChange={e=>setUseAi(e.target.checked)}/> Use POSP AI for this reply. {localMode?'POSP uses your question and recent chat to look up service information. General FAQs may use an external provider with a fixed prompt.':'Share this message, recent chat history and relevant request status with the external AI provider.'}</label>}<label htmlFor="client-support-message">Your message</label><div><textarea id="client-support-message" rows={3} maxLength={2000} value={message} onChange={event=>setMessage(event.target.value)} placeholder="Ask in your own words — typos are okay."/><button type="submit" disabled={busy||!message.trim()}>{busy?'Waiting for reply…':'Send message'}</button></div><small>{message.length}/2000</small></form>
 </section>
}
