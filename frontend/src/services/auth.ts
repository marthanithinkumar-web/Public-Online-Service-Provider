import axios from 'axios'
import { saveToken, saveUser, getToken, clearToken } from './localStorage'
import { apiBase } from './apiBase'

const AUTH_TIMEOUT_MS = 60000
const WARM_TIMEOUT_MS = 60000
const api = axios.create({ baseURL: apiBase, timeout: AUTH_TIMEOUT_MS })
let warmPromise: Promise<boolean> | null = null

let lastWarmResult: {ready:boolean; expiresAt:number} | null = null

export function warmAuthServer(force=false): Promise<boolean>{
  if(warmPromise)return warmPromise
  if(!force && lastWarmResult && Date.now()<lastWarmResult.expiresAt){
    return Promise.resolve(lastWarmResult.ready)
  }
  // Probe Flask's automatic OPTIONS response on the CORS-enabled login route.
  // No credentials or login payload are sent. Reject redirects and SPA fallbacks.
  const controller=new AbortController()
  const timeout=setTimeout(()=>controller.abort(),WARM_TIMEOUT_MS)
  warmPromise=fetch(`${apiBase}/auth/login?probe=connection`,{
    method:'OPTIONS',credentials:'omit',redirect:'error',signal:controller.signal,
  })
    .then(async response=>response.ok && (await response.text()).trim()==='')
    .catch(()=>false)
    .then(ready=>{
      lastWarmResult={ready,expiresAt:Date.now()+15000}
      return ready
    })
    .finally(()=>{clearTimeout(timeout);warmPromise=null})
  return warmPromise
}

function persistSession(data:any){
  if(data?.token){
    saveToken(data.token)
    if(data.user)saveUser(data.user)
  }
  return data
}

export async function register(name:string, phone:string, email:string, password:string){
  const res = await api.post('/auth/register', { name, phone, email, password })
  return persistSession(res.data)
}

export async function login(email:string, password:string){
  // The login pages start this health check on mount. Await the same in-flight
  // warm-up so the credential POST does not race a sleeping Render instance.
  await warmAuthServer()
  try{
    const res = await api.post('/auth/login', { email, password })
    return persistSession(res.data)
  }catch(err:any){
    const transient = err?.code==='ECONNABORTED' || err?.code==='ERR_NETWORK' || !err?.response
    if(!transient)throw err
    await warmAuthServer(true)
    const retry = await api.post('/auth/login', { email, password }, { timeout: AUTH_TIMEOUT_MS })
    return persistSession(retry.data)
  }
}

export async function fetchClientProfile(){
  return (await api.get('/auth/profile', {headers:authHeader()})).data
}

export async function updateClientProfile(payload:any){
  const result=(await api.put('/auth/profile',payload,{headers:authHeader()})).data
  if(result.token)saveToken(result.token)
  if(result.user)saveUser(result.user)
  return result
}

export async function deleteAccount(current_password:string){
  const res = await api.delete('/auth/delete-account', {
    headers: authHeader(),
    data: { current_password }
  })
  clearToken()
  return res.data
}

export function logout(){
  const headers=authHeader()
  if(headers.Authorization)fetch(`${apiBase}/auth/logout`,{method:'POST',headers,keepalive:true}).catch(()=>{})
  clearToken()
}

export function authHeader(): Record<string, string>{
  const t = getToken()
  return t ? { Authorization: 'Bearer ' + t } : {}
}
