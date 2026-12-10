import React from 'react'
import type {JobSource} from '../../services/jobs'

const states=new Map([
  ['success',{label:'Check succeeded',color:'healthy'}],
  ['degraded',{label:'Check degraded',color:'failed'}],
  ['failed',{label:'Check failed',color:'failed'}],
  ['running',{label:'Check in progress',color:''}],
])

function checkTime(value?:string|null){
  const time=Date.parse(value||'')
  return Number.isFinite(time)?new Date(time).toLocaleString('en-IN'):null
}

export default function JobSourceStatus({source}:{source:JobSource}){
  const state=states.get(source.last_sync_status||'')
  const lastCheck=checkTime(source.last_sync_completed_at)
  const lastSuccess=checkTime(source.last_successful_sync_at)
  const failures=Number(source.consecutive_failures||0)
  const details=[state?.label||(lastCheck?'Check status unavailable':'Awaiting first check')]
  if(lastCheck)details.push('Last completed check '+lastCheck)
  if(lastSuccess&&(source.last_sync_status!=='success'||!lastCheck))details.push('Last successful check '+lastSuccess)
  if(failures>0)details.push(failures+' consecutive '+(failures===1?'failure':'failures'))
  return <>
    <span aria-hidden="true" className={'source-status '+(state?.color||'')}/>
    <div><strong>{source.name}</strong><small>{details.join(' · ')}</small></div>
  </>
}
