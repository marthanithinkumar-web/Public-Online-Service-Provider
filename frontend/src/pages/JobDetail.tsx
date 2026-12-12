import React,{useEffect,useMemo,useState} from 'react'
import axios from 'axios'
import {Link,useParams} from 'react-router-dom'
import Seo,{SITE} from '../components/ui/Seo'
import {fetchJob,formatJobDate,jobApplicationStatus,jobCanApply,jobLastVerified,jobPath,jobStatusLabel,JobNotification} from '../services/jobs'
import {apiBase} from '../services/apiBase'

export default function JobDetail(){
  const {slug=''}=useParams();const [job,setJob]=useState<JobNotification|null>(null);const [loading,setLoading]=useState(true);const [error,setError]=useState('');const [jobFee,setJobFee]=useState<number|null>(null)
  useEffect(()=>{let active=true;setLoading(true);fetchJob(slug).then(data=>{if(active)setJob(data.job)}).catch(()=>{if(active)setError('This published job notice is unavailable or has closed.')} ).finally(()=>{if(active)setLoading(false)});return()=>{active=false}},[slug])
  useEffect(()=>{
    let active=true
    axios.get(`${apiBase}/fees/job-assistance`,{timeout:12000}).then(response=>{
      const raw=response.data?.price_inr
      if(typeof raw!=='number' && !(typeof raw==='string' && /^\d+(?:\.\d+)?$/.test(raw.trim())))return
      const fee=Number(raw)
      if(active && Number.isFinite(fee) && fee>=0)setJobFee(fee)
    }).catch(()=>{/* The notice and application links remain usable during a fee outage. */})
    return ()=>{active=false}
  },[])
  const schema=useMemo(()=>job?{'@context':'https://schema.org','@type':'WebPage',name:`${job.title} — ${job.organization}`,url:`${SITE.url}${jobPath(job)}`,description:job.summary||`Official-source recruitment notice from ${job.organization}.`,isPartOf:{'@type':'WebSite',name:SITE.name,url:SITE.url}}:undefined,[job])
  if(loading)return <div className="dashboard-state"><div className="loading-dot"/><p>Loading job notice…</p></div>
  if(error||!job)return <div className="dashboard-state error-state"><h1>Job notice unavailable</h1><p>{error}</p><Link className="btn btn-primary" to="/jobs">View current jobs</Link></div>
  const applyUrl=job.application_url||job.official_notice_url
  const canApply=jobCanApply(job)
  const status=jobApplicationStatus(job)
  const indexable=status==='open'||(status==='deadline_today'&&Boolean(job.deadline_cutoff_time))
  const assistancePath=`/services/apply-government-job?job=${encodeURIComponent(job.slug)}`
  const facts=[['Qualification',job.qualification],['Age limit',job.age_limit],['Official application fee',job.application_fee],['Vacancies',job.vacancies],['Salary',job.salary],['Application starts',job.application_start_date?formatJobDate(job.application_start_date):null]].filter(([,value])=>Boolean(value)) as [string,string][]
  return <article className="job-detail-page"><Seo title={`${job.title} — ${job.organization}`} description={job.summary||`Review the official-source recruitment notice from ${job.organization}.`} path={jobPath(job)} index={String(job.job_type||'').toLowerCase()==='government'&&indexable} schema={schema}/><nav className="breadcrumbs" aria-label="Breadcrumb"><Link to="/">Home</Link><span>/</span><Link to="/jobs">Jobs</Link><span>/</span><span>{job.title}</span></nav><header className="job-detail-header"><div><div className="job-label-row"><span className={`job-type-badge ${job.job_type}`}>{job.job_type}</span>{job.is_featured&&<span className="job-featured">Highlighted</span>}</div><h1>{job.title}</h1><p>{job.organization}</p>{job.location&&<small>{job.location}{job.appointment_type?` · ${job.appointment_type}`:''}</small>}</div><div className="job-detail-deadline"><span>{jobStatusLabel(job)}</span><strong>{formatJobDate(job.deadline)}</strong><small>{jobLastVerified(job)}</small>{canApply?<><Link className="btn btn-primary" to={assistancePath}>Apply with assistance{jobFee!==null?` — ₹${jobFee}`:''}</Link><small>{jobFee===null?'Confirm the current assistance fee and any official application fee before paying.':`Assistance fee ₹${jobFee} plus the confirmed official application fee, if applicable. After confirmation you can pay both together in one transaction.`}</small></>:<small>Application cutoff is not verified for this date. Check the official portal; assisted submission is not promoted.</small>}<a className="text-link" href={applyUrl} target="_blank" rel="noopener noreferrer">{canApply?'Apply directly on official website ↗':'Check official portal ↗'}</a></div></header><div className="job-detail-grid"><section className="dashboard-section"><h2>Eligibility & notice details</h2>{facts.length?<dl className="job-detail-facts">{facts.map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>:<p>The source feed does not contain structured eligibility fields for this notice yet. Use the official notification below for the authoritative criteria; the website will show extracted fields whenever the verified source supplies them.</p>}{job.summary&&<><h2>Summary</h2><p>{job.summary}</p></>}</section><aside className="official-notice-card"><span className="verified-source">✓ {jobStatusLabel(job)} · {jobLastVerified(job)}</span><h2>Official eligibility source</h2><p>Read the complete official notice for any condition not shown above, including reservation rules and required documents. Clients enter OTPs, payment PINs and passwords themselves only on the official portal.</p><a href={job.official_notice_url} target="_blank" rel="noopener noreferrer">View official notification ↗</a>{job.source&&<small>Source: {job.source.name}</small>}</aside></div></article>
}
