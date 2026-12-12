const { test, expect } = require('@playwright/test')

function dateFromToday(offset) {
  const today = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(new Date())
  const date = new Date(`${today}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + offset)
  return date.toISOString().slice(0, 10)
}

function makeJobs() {
  const now = Date.now()
  return Array.from({ length: 12 }, (_, index) => {
    const engineering = index < 4
    const checkedAt = new Date(now - 1000).toISOString()
    return {
      id: index + 1,
      slug: `filter-job-${index + 1}`,
      title: engineering ? `Engineering Assistant ${index + 1}` : `Public Service Notice ${index + 1}`,
      organization: `Sample Board ${index + 1}`,
      job_type: index === 3 || index > 7 ? 'private' : 'government',
      location: engineering ? 'Hyderabad, Telangana' : 'Delhi, India',
      qualification: engineering ? 'Engineering degree' : 'Any graduate',
      deadline: dateFromToday(index + 5),
      published_at: new Date(now - index * 60_000).toISOString(),
      last_seen_at: checkedAt,
      official_notice_url: 'https://example.gov.in/notice',
      application_url: 'https://example.gov.in/apply',
      status: 'published',
      verification_status: 'official_source_checked',
      application_status: 'open',
      is_featured: index === 0,
      source: {
        key: 'sample',
        name: 'Sample Board',
        last_sync_status: 'success',
        last_successful_sync_at: checkedAt,
        last_sync_completed_at: checkedAt,
      },
    }
  })
}

async function openJobs(page, items = makeJobs()) {
  await page.route('**/data/jobs.json', route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ items, sources: [] }),
  }))
  await page.route('**/api/jobs/**', route => route.fulfill({
    contentType: 'application/json',
    status: 503,
    body: JSON.stringify({ error: 'API unavailable' }),
  }))
  const fixtureNow = new Date()
  await page.clock.setFixedTime(fixtureNow)
  await page.goto('/jobs')
  await expect(page.getByRole('heading', { name: 'Current published notices' })).toBeVisible()
  await expect(page.locator('.job-card').first()).toBeVisible()
}

test('job filters stay synchronized with the URL, cap search length, and remain responsive', async ({ page }) => {
  await openJobs(page)

  const search = page.getByLabel('Search job notices')
  const location = page.getByLabel('Location')
  const qualification = page.getByLabel('Qualification')
  const typeGroup = page.getByRole('group', { name: 'Filter jobs by type' })
  const sort = page.getByLabel('Sort')

  await expect(search).toHaveAttribute('maxlength', '120')
  await search.fill('Engineering')
  await page.getByRole('button', { name: 'Search jobs' }).click()
  await expect(page.locator('.job-card')).toHaveCount(4)
  await expect(page).toHaveURL(/q=Engineering/)

  await typeGroup.getByRole('button', { name: 'Government' }).click()
  await expect(page.locator('.job-card')).toHaveCount(3)
  await expect(page).toHaveURL(/type=government/)

  await typeGroup.getByRole('button', { name: 'Private' }).click()
  await expect(page.locator('.job-card')).toHaveCount(1)
  await typeGroup.getByRole('button', { name: 'All' }).click()
  await expect(page.locator('.job-card')).toHaveCount(4)
  await typeGroup.getByRole('button', { name: 'Government' }).click()

  await location.fill('Hyderabad')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page.locator('.job-card')).toHaveCount(3)
  await qualification.fill('Engineering')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page.locator('.job-card')).toHaveCount(3)
  await expect(page).toHaveURL(/location=Hyderabad/)
  await expect(page).toHaveURL(/qualification=Engineering/)

  await sort.selectOption('newest')
  await expect(page.locator('.job-card h3').first()).toContainText('Engineering Assistant 1')
  await expect(page).toHaveURL(/sort=newest/)

  for (const width of [320, 375, 430, 768, 1024]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(page.getByRole('heading', { name: 'Current published notices' })).toBeVisible()
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow, `horizontal overflow at ${width}px`).toBeLessThanOrEqual(1)
  }
})

test('featured, deadline, empty-result, reset, and pagination controls work', async ({ page }) => {
  await openJobs(page)

  await expect(page).not.toHaveURL(/featured=/)
  await expect(page.getByLabel('Featured only')).not.toBeChecked()
  await page.getByLabel('Featured only').click()
  await expect(page.locator('.job-card')).toHaveCount(1)
  await expect(page).toHaveURL(/featured=true/)
  await page.getByLabel('Featured only').click()
  await expect(page).not.toHaveURL(/featured=/)

  await expect(page.locator('.job-card')).toHaveCount(10)
  await page.locator('#job-deadline').selectOption('closing_soon')
  await expect(page).toHaveURL(/deadline=closing_soon/)
  await expect(page.getByLabel('Featured only')).not.toBeChecked()
  await expect(page.locator('.job-card')).toHaveCount(3)

  await page.locator('#job-deadline').selectOption('this_month')
  const todayMonth = dateFromToday(0).slice(0, 7)
  const matching = makeJobs().filter(job => job.deadline.slice(0, 7) === todayMonth)
  const cards = page.locator('.job-card')
  await expect(cards).toHaveCount(Math.min(10, matching.length))
  const filteredPages = [...await cards.allTextContents()]
  if (matching.length > 10) {
    await page.getByRole('button', { name: 'Next' }).click()
    await expect(cards).toHaveCount(matching.length - 10)
    filteredPages.push(...await cards.allTextContents())
    await page.getByRole('button', { name: 'Previous' }).click()
  }
  for (const job of matching) expect(filteredPages.some(card => card.includes(job.title))).toBe(true)

  await page.getByLabel('Search job notices').fill('no matching notice')
  await page.getByRole('button', { name: 'Search jobs' }).click()
  await expect(page.locator('.job-card')).toHaveCount(0)
  await expect(page.getByText('No matching published notices')).toBeVisible()

  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect(page.locator('.job-card')).toHaveCount(10)
  await expect(page).not.toHaveURL(/(?:q|featured|deadline|type|location|qualification|sort|page)=/)
  await page.getByRole('button', { name: 'Next' }).click()
  await expect(page.locator('.job-card')).toHaveCount(2)
  await expect(page.getByText('Page 2 of 2')).toBeVisible()
  await page.getByRole('button', { name: 'Previous' }).click()
  await expect(page.locator('.job-card')).toHaveCount(10)
})

test('job directory displays a filtered API page before using the snapshot', async ({page}) => {
  const item = makeJobs()[3]
  await page.route('**/api/jobs/**', route => {
    const query = new URL(route.request().url()).searchParams
    const items = query.get('type') === 'private' ? [item] : []
    return route.fulfill({json: {items, total: items.length, count: items.length, page: 1, limit: 10}})
  })
  await page.goto('/jobs?type=private')
  await expect(page.locator('.job-card')).toHaveCount(1)
  await expect(page.locator('.job-card')).toContainText(item.title)
})


test('job search preserves Telugu and Hindi terms in the public snapshot', async ({ page }) => {
  const jobs = makeJobs()
  jobs[0].title = 'తెలంగాణ Engineering'
  jobs[1].title = 'भर्ती'
  await openJobs(page, jobs)
  const search = page.getByLabel('Search job notices')
  const submit = page.getByRole('button', { name: 'Search jobs' })
  for (const [query, title] of [['తెలంగాణ-engineering', jobs[0].title], ['भर्ती', jobs[1].title]]) {
    await search.fill(query)
    await submit.click()
    await expect(page.locator('.job-card')).toHaveCount(1)
    await expect(page.locator('.job-card')).toContainText(title)
  }
  await search.fill('ఉద్యోగం')
  await submit.click()
  await expect(page.locator('.job-card')).toHaveCount(0)
})


test('govt and qualification search terms combine in the snapshot', async ({ page }) => {
  await openJobs(page)
  await page.getByLabel('Search job notices').fill('govt engineering')
  await page.getByRole('button', { name: 'Search jobs' }).click()
  await expect(page.locator('.job-card')).toHaveCount(3)
  await expect(page.getByText('Engineering Assistant 4', {exact: true})).toHaveCount(0)
})


test('job snapshot rejects invalid publication evidence and duplicate listings',async({page})=>{
  const jobs=makeJobs()
  jobs[1].application_status='closed'
  delete jobs[2].application_status
  jobs[3].verification_status='needs_review'
  jobs[4].source.last_sync_status='running'
  jobs[5].source_checked_at=new Date(Date.now()-40*3600000).toISOString()
  jobs[6].application_url='http://example.gov.in/apply'
  jobs[7].official_notice_url=''
  jobs[8].slug=jobs[0].slug
  jobs[9].application_start_date=dateFromToday(1)
  jobs[10].application_start_date='2026-02-30'
  jobs[11].application_start_date=dateFromToday(0)
  await openJobs(page,jobs)
  await expect(page.locator('.job-card')).toHaveCount(2)
  await expect(page.getByText(jobs[11].title,{exact:true})).toBeVisible()
  await expect(page.getByText('Engineering Assistant 1',{exact:true})).toBeVisible()
  await expect(page.getByText('Engineering Assistant 2',{exact:true})).toHaveCount(0)
})

test('job snapshot refreshes on the next filter request after its cache expires',async({page})=>{
  const jobs=makeJobs()
  await openJobs(page,jobs)
  await page.route('**/data/jobs.json', route=>route.fulfill({json:{items:[jobs[0]],sources:[]}}))
  await page.clock.setFixedTime(new Date(Date.now()+61000))
  await page.getByRole('button',{name:'Government',exact:true}).click()
  await expect(page.locator('.job-card')).toHaveCount(1)
  await expect(page.locator('.job-card')).toContainText('Engineering Assistant 1')
})

test('job filter changes hide prior notices while loading and after failure, then retry the same filter',async({page})=>{
  const jobs=makeJobs()
  const government=jobs[0], privateJob=jobs[3]
  let recovered=false
  let release
  const waiting=new Promise(resolve=>{release=resolve})
  await page.route('**/data/jobs.json',route=>route.fulfill({status:503,body:''}))
  await page.route('**/api/jobs/sources',route=>route.fulfill({json:{items:[]}}))
  await page.route('**/api/jobs/?**',async route=>{
    const isPrivate=new URL(route.request().url()).searchParams.get('type')==='private'
    if(isPrivate&&!recovered){
      await waiting
      return route.fulfill({status:503,body:''})
    }
    const items=[isPrivate?privateJob:government]
    return route.fulfill({json:{items,count:1,total:1}})
  })
  await page.goto('/jobs')
  const cards=page.locator('.job-card')
  await expect(cards).toContainText(government.title)
  try{
    await page.getByRole('button',{name:'Private',exact:true}).click()
    await expect(page.getByText('Loading current notices…')).toBeVisible()
    await expect(cards).toHaveCount(0,{timeout:1800})
  }finally{release()}
  await expect(page.getByRole('alert')).toContainText('could not load')
  await expect(cards).toHaveCount(0)
  recovered=true
  await page.getByRole('button',{name:'Try again'}).click()
  await expect(cards).toHaveCount(1)
  await expect(cards).toContainText(privateJob.title)
  await expect(page).toHaveURL(/type=private/)
})

test('official source health distinguishes a current failure from an earlier successful check',async({page})=>{
  const source={key:'board',name:'Fixture board',listing_url:'https://example.gov.in/jobs',
    last_sync_status:'failed',last_sync_completed_at:'2026-12-05T10:00:00Z',
    last_successful_sync_at:'2026-11-19T10:00:00Z',consecutive_failures:35}
  const sources=[source,{...source,key:'degraded',name:'Degraded board',last_sync_status:'degraded',consecutive_failures:1},
    {...source,key:'healthy',name:'Healthy board',last_sync_status:'success',consecutive_failures:0},
    {key:'new',name:'New board',listing_url:source.listing_url}]
  await page.route('**/data/jobs.json',route=>route.fulfill({json:{items:[],sources}}))
  await page.route('**/api/jobs/**',route=>route.fulfill({json:{items:[],total:0}}))
  await page.goto('/jobs')
  const failed=page.getByRole('link',{name:/Fixture board/})
  await expect(failed).toContainText('Check failed')
  await expect(failed).toContainText('Last completed check')
  await expect(failed).toContainText('Last successful check')
  await expect(failed).toContainText('35 consecutive failures')
  const degraded=page.getByRole('link',{name:/Degraded board/})
  await expect(degraded).toContainText('Check degraded')
  await expect(degraded).toContainText('1 consecutive failure')
  await expect(degraded.locator('.healthy')).toHaveCount(0)
  await expect(page.getByRole('link',{name:/Healthy board/})).toContainText('Check succeeded')
  await expect(page.getByRole('link',{name:/New board/})).toContainText('Awaiting first check')
})

test('job detail quotes only a confirmed assistance fee and keeps both application links',async({page})=>{
  const job=makeJobs()[0]
  await page.route('**/data/jobs.json',route=>route.fulfill({json:{items:[job],sources:[]}}))
  let reply={status:503,body:''}
  let release
  const wait=new Promise(resolve=>{release=resolve})
  await page.route('**/api/fees/job-assistance',async route=>{
    await wait
    await route.fulfill(reply)
  })
  const assistance=page.getByRole('link',{name:/Apply with assistance/})
  const direct=page.getByRole('link',{name:/Apply directly on official website/})
  const feeResponse=()=>page.waitForResponse(r=>r.url().endsWith('/api/fees/job-assistance'))
  const firstResponse=feeResponse()
  try{
    await page.goto('/jobs/'+job.slug,{waitUntil:'domcontentloaded'})
    await expect(assistance).toHaveText('Apply with assistance')
    await expect(direct).toHaveAttribute('href',job.application_url)
  }finally{release()}
  await firstResponse
  await expect(assistance).toHaveText('Apply with assistance')
  for(const [value,label] of [[null,'Apply with assistance'],['','Apply with assistance'],[0,'Apply with assistance — ₹0'],[47.5,'Apply with assistance — ₹47.5']]){
    reply={json:{price_inr:value}}
    await Promise.all([feeResponse(),page.reload({waitUntil:'domcontentloaded'})])
    await expect(assistance).toHaveText(label)
    await expect(assistance).toHaveAttribute('href','/services/apply-government-job?job='+job.slug)
  }
})
