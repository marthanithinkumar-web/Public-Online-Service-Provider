import React,{useEffect,useState} from 'react'
import {warmAuthServer} from '../../services/auth'

export default function AuthServerStatus(){
  const [attempt,setAttempt]=useState(0)
  const [status,setStatus]=useState<'connecting'|'ready'|'unavailable'>('connecting')
  useEffect(()=>{
    let mounted=true
    warmAuthServer(attempt>0).then(ready=>{
      if(mounted)setStatus(ready?'ready':'unavailable')
    })
    return ()=>{mounted=false}
  },[attempt])

  if(status==='ready')return null
  return <div className="auth-hint">
    <p role="status">{status==='connecting'?'Connecting to the secure server…':'Could not confirm the server connection. You can still try signing in.'}</p>
    {status==='unavailable'&&<button type="button" onClick={()=>{
      setStatus('connecting')
      setAttempt(value=>value+1)
    }}>Retry connection</button>}
  </div>
}
