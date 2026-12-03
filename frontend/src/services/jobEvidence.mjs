// Publication evidence used by the browser fallback and static SEO build.
export function hasJobPublicationEvidence(job, now = Date.now()) {
  if (job?.status !== 'published' || !['open', 'deadline_today'].includes(job.application_status)) return false
  if (job.verification_status !== 'official_source_checked' || ![job.slug, job.title].every(value => typeof value === 'string' && value.trim())) return false
  if (![job.official_notice_url, job.application_url].every(url => typeof url === 'string' && url.trim().startsWith('https://'))) return false
  const source = job.source
  if (String(source?.last_sync_status || '').toLowerCase() !== 'success') return false
  const timestamps = [source.last_successful_sync_at, job.source_checked_at || source.last_successful_sync_at, job.last_seen_at]
  return timestamps.every(value => {
    const age = now - Date.parse(value)
    return Number.isFinite(age) && age >= -5 * 60_000 && age <= 36 * 3_600_000
  })
}
