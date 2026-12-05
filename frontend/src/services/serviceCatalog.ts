import axios from 'axios'
import {apiBase} from './apiBase'
import {fetchPublicScholarshipAssistanceFee} from './fees'

const CACHE_KEY='psp_service_catalog_v2'
const MAX_AGE_MS=15*60*1000
const STALE_MAX_AGE_MS=7*24*60*60*1000
const REQUEST_TIMEOUT_MS=3500
let request:Promise<any[]>|null=null
let catalogRevision=0
let scholarshipFeeRequest:Promise<number|null>|null=null
let snapshotRequest:Promise<any[]>|null=null
let snapshotItems:any[]|null=null
let snapshotExpiresAt=0

function normalizeSnapshotService(item:any){
  if(!item||typeof item.name!=='string')return null
  const slug=slugifyServiceName(item.slug||item.name)
  return {...item,slug,__seoSnapshot:true,requirements:item.requirements||{}}
}

function schemaTypeIncludes(value:any,type:string){
  const types=Array.isArray(value)?value:[value]
  return types.some(item=>String(item||'').toLowerCase()===type.toLowerCase())
}

export function readPrerenderedService(slug?:string){
  if(typeof document==='undefined'||typeof window==='undefined'||!slug)return null
  try{
    const raw=document.getElementById('structured-data')?.textContent||''
    const parsed=JSON.parse(raw)
    const entries=Array.isArray(parsed)?parsed:[parsed]
    const normalized=slugifyServiceName(slug)
    const expectedPath=`/services/${normalized}`
    const schema=entries.find(item=>{
      if(!item||!schemaTypeIncludes(item['@type'],'Service'))return false
      const path=new URL(String(item.url||''),window.location.origin).pathname.replace(/\/+$/,'')||'/'
      return path===expectedPath
    })
    if(!schema?.name)return null
    return normalizeSnapshotService({name:String(schema.name),description:String(schema.description||''),category:String(schema.serviceType||'Public Services'),slug:normalized})
  }catch{return null}
}

async function fetchSnapshotCatalog(){
  if(snapshotItems && Date.now()<snapshotExpiresAt)return snapshotItems
  if(snapshotRequest)return snapshotRequest
  const controller=new AbortController()
  const timeout=window.setTimeout(()=>controller.abort(),REQUEST_TIMEOUT_MS)
  snapshotRequest=fetch('/seo-catalog.json',{cache:'no-cache',signal:controller.signal,headers:{Accept:'application/json'}}).then(async response=>{
    if(!response.ok)throw new Error('Service snapshot is unavailable.')
    const data=await response.json()
    if(!Array.isArray(data))throw new Error('Service snapshot is invalid.')
    snapshotItems=data.map(normalizeSnapshotService).filter(Boolean)
    snapshotExpiresAt=Date.now()+MAX_AGE_MS
    return snapshotItems
  }).finally(()=>{window.clearTimeout(timeout);snapshotRequest=null})
  return snapshotRequest
}

export async function fetchPublishedServices():Promise<any[]>{
  const items=await fetchSnapshotCatalog()
  return items.map(item=>({...item,id:`snapshot-${item.slug}`,price_inr:null,__catalogFallback:true}))
}

export async function fetchServiceSnapshot(slug:string){
  const normalized=slugifyServiceName(slug)
  return (await fetchSnapshotCatalog()).find(item=>item.slug===normalized)||null
}

function readCatalogEntry(allowStale=false):{saved_at:number;items:any[]}|null{
  try{
    const cached=JSON.parse(localStorage.getItem(CACHE_KEY)||'null')
    const maxAge=allowStale?STALE_MAX_AGE_MS:MAX_AGE_MS
    if(!cached || !Number.isFinite(cached.saved_at) || !Array.isArray(cached.items))return null
    const age=Date.now()-cached.saved_at
    if(age<0 || age>=maxAge)return null
    return {saved_at:cached.saved_at,items:cached.items.filter((item:any)=>item&&Number.isFinite(Number(item.id))&&typeof item.name==='string')}
  }catch{return null}
}

export function readCachedServices(allowStale=false):any[]{
  return readCatalogEntry(allowStale)?.items||[]
}

function saveCatalog(items:any[],savedAt:number){
  try{localStorage.setItem(CACHE_KEY,JSON.stringify({saved_at:savedAt,items}))}catch{}
}

function isScholarshipService(item:any){
  const category=typeof item?.category==='string'?item.category:item?.category?.name||''
  return /scholarship/i.test([item?.name,item?.catalog_name,category].join(' '))
}

async function applyCurrentScholarshipFee(items:any[]):Promise<any[]>{
  if(!items.some(isScholarshipService))return items
  if(!scholarshipFeeRequest){
    scholarshipFeeRequest=fetchPublicScholarshipAssistanceFee()
      .then(result=>result?.price_inr != null && Number.isFinite(Number(result.price_inr))?Math.max(0,Number(result.price_inr)):null)
      .catch(()=>null)
      .finally(()=>{scholarshipFeeRequest=null})
  }
  const currentFee=await scholarshipFeeRequest
  if(currentFee===null)return items
  return items.map(item=>isScholarshipService(item)?{...item,price_inr:currentFee}:item)
}

export async function fetchServiceCatalog(force=false):Promise<any[]>{
  if(request)return request
  const cached=readCatalogEntry()
  const revision=catalogRevision
  if(cached?.items.length&&!force){
    const items=await applyCurrentScholarshipFee(cached.items)
    if(items!==cached.items && revision===catalogRevision && readCatalogEntry()?.saved_at===cached.saved_at){
      saveCatalog(items,cached.saved_at)
    }
    return items
  }
  request=axios.get(`${apiBase}/services`,{timeout:REQUEST_TIMEOUT_MS})
    .then(async response=>{
      if(!Array.isArray(response.data))throw new Error('The service catalog response is invalid.')
      const savedAt=Date.now()
      const items=await applyCurrentScholarshipFee(response.data)
      if(revision===catalogRevision)saveCatalog(items,savedAt)
      return items
    })
    .catch(async()=>{
      // Keep homepage discovery useful while the API is waking or unavailable.
      // The snapshot has no authoritative current price, so the UI must label it as such.
      return fetchPublishedServices()
    })
    .finally(()=>{request=null})
  return request
}

export function clearServiceCatalog(){catalogRevision++;try{localStorage.removeItem(CACHE_KEY)}catch{}}

export function slugifyServiceName(value:string){
  return String(value||'').normalize('NFKD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'')||'service'
}

export function servicePath(service:any){
  return `/services/${service?.slug||slugifyServiceName(service?.name)}`
}

const ACTION_WORDS=new Set(['apply','application','applications','assistance','service','services'])
export function normalizeServiceSearch(value:string){
  return value.normalize('NFC').toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu,' ').trim()
    .split(' ').map(word=>word==='govt'?'government':word).join(' ')
}

export function serviceSearchTokens(value:string){
  return normalizeServiceSearch(value).split(' ').filter(token=>token&&!ACTION_WORDS.has(token))
}

export function isHomepageHighlightEligible(service:any){
  const identity=`${service?.name||''} ${service?.catalog_name||''}`.toLowerCase()
  return !identity.includes('official document pdf access')
}
