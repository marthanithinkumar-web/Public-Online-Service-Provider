// Publication evidence used by the browser fallback and static SEO build.
function hasOpened(job, now) {
  const start = job.application_start_date
  if (start == null) return true
  if (typeof start !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(start) || start.startsWith('0000')) return false
  const day = new Date(start + 'T00:00:00Z')
  if (!Number.isFinite(day.getTime()) || day.toISOString().slice(0, 10) !== start) return false
  try {
    const formatter = new Intl.DateTimeFormat('en-CA', {
      timeZone: job.deadline_timezone || 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit',
    })
    const fields = Object.fromEntries(formatter.formatToParts(now).map(part => [part.type, part.value]))
    return start <= `${fields.year}-${fields.month}-${fields.day}`
  } catch {
    return false
  }
}

export function hasJobPublicationEvidence(job, now = Date.now()) {
  if (job?.status !== 'published' || !['open', 'deadline_today'].includes(job.application_status)) return false
  if (job.verification_status !== 'official_source_checked' || ![job.slug, job.title].every(value => typeof value === 'string' && value.trim())) return false
  if (![job.official_notice_url, job.application_url].every(url => typeof url === 'string' && url.trim().startsWith('https://'))) return false
  const source = job.source
  if (String(source?.last_sync_status || '').toLowerCase() !== 'success') return false
  if (!hasOpened(job, now)) return false
  const timestamps = [source.last_successful_sync_at, job.source_checked_at || source.last_successful_sync_at, job.last_seen_at]
  return timestamps.every(value => {
    const age = now - Date.parse(value)
    return Number.isFinite(age) && age >= -5 * 60_000 && age <= 36 * 3_600_000
  })
}
