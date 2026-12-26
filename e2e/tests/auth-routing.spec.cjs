const { test, expect } = require('@playwright/test')

function fakeJwt({ userId = 101, isAdmin = false } = {}) {
  const encode = (value) => Buffer.from(JSON.stringify(value)).toString('base64url')
  return `${encode({ alg: 'none', typ: 'JWT' })}.${encode({ user_id: userId, is_admin: isAdmin, exp: Math.floor(Date.now() / 1000) + 3600 })}.e2e`
}

async function installSession(page, { isAdmin = false } = {}) {
  const token = fakeJwt({ isAdmin })
  const user = {
    id: isAdmin ? 1 : 101,
    name: isAdmin ? 'E2E Admin' : 'E2E Client',
    email: isAdmin ? 'admin-e2e@example.test' : 'client-e2e@example.test',
    is_admin: isAdmin,
  }
  await page.addInitScript(({ token, user }) => {
    localStorage.setItem('psp_token', token)
    localStorage.setItem('psp_user', JSON.stringify(user))
  }, { token, user })
}

async function mockClientWorkspace(page) {
  await page.route('**/api/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
  })
  await page.route('**/api/orders/mine', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' })
  })
  await page.route('**/api/notifications', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], unread: 0 }) })
  })
  await page.route('**/api/auth/profile', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ user: { id: 101, name: 'E2E Client', email: 'client-e2e@example.test', is_admin: false } }),
    })
  })
}

test('unauthenticated client workspace redirects to login and preserves destination', async ({ page }) => {
  await page.goto('/my-orders')
  await expect(page).toHaveURL(/\/login\?returnTo=/)
  const current = new URL(page.url())
  expect(current.pathname).toBe('/login')
  expect(current.searchParams.get('returnTo')).toBe('/my-orders')
})

test('unauthenticated admin workspace redirects to admin login', async ({ page }) => {
  await page.goto('/admin/dashboard')
  await expect(page).toHaveURL(/\/admin\/login\?returnTo=/)
  const current = new URL(page.url())
  expect(current.pathname).toBe('/admin/login')
  expect(current.searchParams.get('returnTo')).toBe('/admin/dashboard')
})

test('public service page remains crawlable when the live API lookup fails', async ({ page }) => {
  await page.route('**/api/services/by-slug/pan-card-new-application', async (route) => {
    await route.abort('failed')
  })
  await page.goto('/services/pan-card-new-application')
  await expect(page.getByRole('heading', { name: 'PAN Card - New Application', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Service unavailable', exact: true })).toHaveCount(0)
})

test('startup-only service remains crawlable when the API is unavailable', async ({ page }) => {
  await page.route('**/api/services/by-slug/residence-certificate', async (route) => {
    await route.abort('failed')
  })
  await page.goto('/services/residence-certificate')
  await expect(page.getByRole('heading', { name: 'Residence Certificate', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Service unavailable', exact: true })).toHaveCount(0)
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute('href', 'https://pospindia.onrender.com/services/residence-certificate')
})

test('client session cannot enter admin routes', async ({ page }) => {
  await installSession(page, { isAdmin: false })
  await mockClientWorkspace(page)
  await page.goto('/admin/dashboard')
  await expect(page).toHaveURL(/\/my-orders$/)
  await expect(page.getByRole('heading', { name: /Welcome, E2E Client/i })).toBeVisible()
})

test('admin session cannot enter client-only routes', async ({ page }) => {
  await installSession(page, { isAdmin: true })
  await page.route('**/api/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
  })
  await page.goto('/my-orders')
  await expect(page).toHaveURL(/\/admin\/dashboard$/)
})

test('client session can load its authenticated workspace in Chromium', async ({ page }) => {
  await installSession(page, { isAdmin: false })
  await mockClientWorkspace(page)
  await page.goto('/my-orders')
  await expect(page).toHaveURL(/\/my-orders$/)
  await expect(page.getByRole('heading', { name: /Welcome, E2E Client/i })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Government Services', exact: true })).toBeVisible()

  await page.goto('/my-orders#notifications')
  await expect(page).toHaveURL(/\/my-orders#notifications$/)
  await expect(page.getByRole('heading', { name: 'Notifications', exact: true, level: 1 })).toBeVisible()
  await expect(page.getByText('No notifications.')).toBeVisible()
})

test('primary Services navigation opens the service directory and Track Request preserves the tracking destination', async ({ page }) => {
  await page.goto('/')
  const primary = page.getByRole('navigation', { name: 'Primary navigation' })
  await primary.getByRole('link', { name: 'Services', exact: true }).click()
  await expect(page).toHaveURL(/\/government-services$/)
  await expect(page.getByRole('heading', { name: 'Government Services', level: 1 })).toBeVisible()

  await page.goto('/')
  await page.getByRole('navigation', { name: 'Primary navigation' }).getByRole('link', { name: 'Track Request', exact: true }).click()
  await expect(page).toHaveURL(/\/login\?returnTo=/)
  const current = new URL(page.url())
  expect(current.searchParams.get('returnTo')).toBe('/my-orders#track')
})

test('authenticated desktop and mobile Track Request links open the tracking view instead of the dashboard home', async ({ page }) => {
  await installSession(page, { isAdmin: false })
  await mockClientWorkspace(page)
  await page.goto('/')

  await page.getByRole('navigation', { name: 'Primary navigation' }).getByRole('link', { name: 'Track Request', exact: true }).click()
  await expect(page).toHaveURL(/\/my-orders#track$/)
  await expect(page.getByRole('heading', { name: 'Track My Request', exact: true, level: 1 })).toBeVisible()

  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByRole('button', { name: 'Open navigation menu' }).click()
  await page.getByRole('navigation', { name: 'Mobile navigation' }).getByRole('link', { name: 'Track My Request', exact: true }).click()
  await expect(page).toHaveURL(/\/my-orders#track$/)
  await expect(page.getByRole('heading', { name: 'Track My Request', exact: true, level: 1 })).toBeVisible()
})


test('homepage hides the generic assistance fee and does not request it', async ({ page }) => {
  let homepageFeeRequested = false
  await page.route('**/api/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
  })
  await page.route('**/api/services/homepage-assistance-fee', async (route) => {
    homepageFeeRequested = true
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ price_inr: 45 }) })
  })
  await page.goto('/')
  await expect(page.getByText('Homepage assistance fee', { exact: true })).toHaveCount(0)
  expect(homepageFeeRequested).toBe(false)
})

test('homepage scholarship search shows the service without displaying an assistance fee', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
  })
  await page.route('**/api/services', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([{
        id: 501,
        name: 'National Scholarship Portal (NSP) Assistance',
        category: 'Scholarships & Student Welfare',
        price_inr: 30,
        official_fee_status: 'none',
        official_fee_inr: 0,
        keywords: 'scholarship nsp student',
        is_active: true,
      }]),
    })
  })
  await page.route('**/api/fees/scholarship-assistance', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify({ price_inr: 85, official_fee_inr: 0, official_fee_status: 'none' }),
    })
  })
  await page.route('**/api/services/homepage-assistance-fee', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ price_inr: 30 }) })
  })
  await page.goto('/')
  await page.locator('#service-search input[type="search"]').fill('scholarship')
  const card = page.locator('#service-search .service-card').filter({ hasText: 'National Scholarship Portal (NSP) Assistance' })
  await expect(card.getByRole('link', { name: 'View & apply' })).toBeVisible()
  await expect(card).not.toContainText(/₹|assistance fee/i)
})

test('client login waits for the in-flight Render API warm-up before posting credentials', async ({ page }) => {
  let releaseWarmup
  const warmupGate = new Promise((resolve) => { releaseWarmup = resolve })
  let healthStarted = false
  let healthFinished = false
  let loginRequestedBeforeWarmup = null
  const token = fakeJwt({ userId: 101, isAdmin: false })

  await page.route('**/api/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
  })
  await page.route('**/api/auth/login?probe=connection', async (route) => {
    healthStarted = true
    await warmupGate
    healthFinished = true
    await route.fulfill({ status: 200, body: '' })
  })
  await page.route('**/api/auth/login', async (route) => {
    loginRequestedBeforeWarmup = !healthFinished
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        token,
        user: { id: 101, name: 'E2E Client', email: 'client-e2e@example.test', is_admin: false },
      }),
    })
  })
  await page.route('**/api/auth/profile', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ user: { id: 101, name: 'E2E Client', email: 'client-e2e@example.test', is_admin: false } }),
    })
  })
  await page.route('**/api/orders/mine', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' })
  })
  await page.route('**/api/notifications', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], unread: 0 }) })
  })

  await page.goto('/login')
  await expect.poll(() => healthStarted).toBe(true)
  await page.getByLabel('Email Address').fill('client-e2e@example.test')
  await page.getByLabel('Password').first().fill('test-password')
  await page.getByRole('button', { name: 'Login', exact: true }).click()
  await page.waitForTimeout(100)
  expect(loginRequestedBeforeWarmup).toBe(null)
  releaseWarmup()
  await expect(page).toHaveURL(/my-orders$/)
  expect(loginRequestedBeforeWarmup).toBe(false)
})


test('administrator login also waits for the in-flight Render API warm-up', async ({ page }) => {
  let releaseWarmup
  const warmupGate = new Promise((resolve) => { releaseWarmup = resolve })
  let healthStarted = false
  let healthFinished = false
  let loginRequestedBeforeWarmup = null
  const token = fakeJwt({ userId: 1, isAdmin: true })

  await page.route('**/api/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
  })
  await page.route('**/api/auth/login?probe=connection', async (route) => {
    healthStarted = true
    await warmupGate
    healthFinished = true
    await route.fulfill({ status: 200, body: '' })
  })
  await page.route('**/api/auth/login', async (route) => {
    loginRequestedBeforeWarmup = !healthFinished
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        token,
        user: { id: 1, name: 'E2E Admin', email: 'admin-e2e@example.test', is_admin: true },
      }),
    })
  })

  await page.goto('/admin/login')
  await expect.poll(() => healthStarted).toBe(true)
  await page.getByLabel('Email address').fill('admin-e2e@example.test')
  await page.getByLabel('Password').first().fill('test-password')
  await page.getByRole('button', { name: 'Sign in securely' }).click()
  await page.waitForTimeout(100)
  expect(loginRequestedBeforeWarmup).toBe(null)
  releaseWarmup()
  await expect(page).toHaveURL(/dashboard$/)
  expect(loginRequestedBeforeWarmup).toBe(false)
})

test('notice reader extracts local text and image lines without sending them in chat', async ({page}) => {
  await installSession(page)
  await mockClientWorkspace(page)
  await page.route('**/api/messages/mine', route => route.fulfill({json:{items:[], ai_enabled:true, ai_local_mode:true}}))
  await page.addInitScript(() => {
    window.TextDetector = class { async detect() { return [{rawValue:'Eligibility: image fixture'}] } }
  })
  const sent = []
  page.on('request', request => {
    if (request.method() !== 'GET') sent.push(request.url())
  })
  await page.goto('/messages')
  const summary = page.getByText('Read a public notice on this device', {exact:true})
  await summary.click()
  const file = page.getByLabel('Notice file')
  await file.setInputFiles({name:'notice.txt', mimeType:'text/plain', buffer:Buffer.from('Heading\nअंतिम तिथि: 4 मई\nDocuments: example only')})
  await expect(page.getByText('अंतिम तिथि: 4 मई', {exact:true})).toBeVisible()
  await expect(page.getByText('Documents: example only', {exact:true})).toBeVisible()
  await file.setInputFiles({name:'notice.png', mimeType:'image/png', buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII=','base64')})
  await expect(page.getByText('Eligibility: image fixture', {exact:true})).toBeVisible()
  await expect(page.getByText('Documents: example only', {exact:true})).toHaveCount(0)
  await expect(page.getByLabel('Your message')).toHaveValue('')
  await summary.click()
  await summary.click()
  await expect(page.getByText('Eligibility: image fixture', {exact:true})).toHaveCount(0)
  await page.evaluate(() => { window.TextDetector = undefined })
  await file.setInputFiles({name:'notice.png', mimeType:'image/png', buffer:Buffer.from([0])})
  await expect(page.getByText(/This browser cannot read text from images/)).toBeVisible()
  await file.setInputFiles({name:'large.txt', mimeType:'text/plain', buffer:Buffer.alloc(256 * 1024 + 1)})
  await expect(page.getByText(/Choose a text file smaller/)).toBeVisible()
  expect(sent.filter(url => url.includes('/messages'))).toEqual([])
})


test('admin streaming check displays complete output and discards incomplete replies', async ({page}) => {
  await installSession(page, { isAdmin:true })
  await page.route('**/api/**', route => route.fulfill({json:{}}))
  await page.route('**/api/admin/ai/overview', route => route.fulfill({json:{
    ai:{free_routing:{providers:{groq:{eligible:true,cooling_down:false,remaining_requests:2}},shared:{orders:{admin:[],client:['groq']}},counts:{},events:[]}},
  }}))
  let complete = true
  let provider = 'builtin'
  await page.route('**/api/admin/ai/support-check/stream', async route => {
    expect(route.request().postDataJSON()).toEqual({role:'client',language:'Telugu',provider})
    const body = complete ? '{"text":"₹"}\n{"text":"73"}\n{"done":true}\n' : '{"text":"partial"}\n'
    await route.fulfill({contentType:'application/x-ndjson',body})
  })
  await page.goto('/admin/ai-operations')
  await page.getByText('Test answer streaming',{exact:true}).click()
  const groqOption = page.getByLabel('Streaming provider').locator('option[value="groq"]')
  await expect(groqOption).toHaveJSProperty('disabled', true)
  await page.getByLabel('Model role').selectOption('client')
  await expect(groqOption).toHaveJSProperty('disabled', false)
  await page.getByLabel('Language',{exact:true}).selectOption('Telugu')
  const run = page.getByRole('button',{name:'Run streaming check'})
  await run.click()
  await expect(page.getByText('Stream complete.',{exact:true})).toBeVisible()
  await expect(page.getByText('₹73',{exact:true})).toBeVisible()
  complete = false
  provider = 'groq'
  await page.getByLabel('Streaming provider').selectOption(provider)
  await run.click()
  await expect(page.getByText('The stream ended early.',{exact:true})).toBeVisible()
  await expect(page.getByText('partial',{exact:true})).toHaveCount(0)
})

test('homepage can search published services before the live catalog responds', async ({page}) => {
  let release
  const waiting = new Promise(resolve => { release=resolve })
  await page.route('**/seo-catalog.json', route=>route.fulfill({json:[
    {slug:'example-notice',name:'Example published notice',category:'Certificates'}
  ]}))
  await page.route('**/api/services', async route=>{
    await waiting
    await route.fulfill({json:[{id:7,slug:'example-live',name:'Example live notice',category:'Certificates'}]})
  })
  await page.route('**/api/fees/**', route=>route.fulfill({json:{}}))
  try {
    await page.goto('/',{waitUntil:'domcontentloaded'})
    const search=page.locator('#service-search')
    await search.getByRole('searchbox').fill('Example')
    await expect(search.getByRole('link',{name:'Example published notice'})).toBeVisible({timeout:3000})
    await expect(search.getByRole('button',{name:'Try again'})).toHaveCount(0)
    release()
    await expect(search.getByRole('link',{name:'Example live notice'})).toBeVisible()
    await expect(search.getByRole('link',{name:'Example published notice'})).toHaveCount(0)
  }finally{release()}
})

test('client support streams a public FAQ and keeps its saved answer', async ({page})=>{
  await installSession(page)
  await mockClientWorkspace(page)
  let posted=0
  await page.route('**/api/messages/mine', async route=>{
    if(route.request().method()==='GET') return route.fulfill({json:{items:[],ai_local_mode:true,ai_enabled:true}})
    posted++
    expect(route.request().postDataJSON()).toEqual({message:'What is POSP?',use_ai:true})
    expect(route.request().headers().accept).toBe('application/x-ndjson')
    const item={id:10,sender_role:'client',message:'What is POSP?',created_at:'2026-11-25T09:00:00Z'}
    const ai_item={...item,id:11,sender_role:'ai',message:'POSP helps with applications.'}
    await route.fulfill({status:201,contentType:'application/x-ndjson',
      body:[{text:'Discard this partial'},{reset:true},{done:{item,ai_item,ai_handoff:false}}].map(x=>JSON.stringify(x)).join('\n')+'\n'})
  })
  await page.goto('/messages')
  await page.getByLabel(/Use POSP AI for this reply/).check()
  await page.getByLabel('Your message').fill('What is POSP?')
  await page.getByRole('button',{name:'Send message',exact:true}).click()
  await expect(page.getByText('POSP helps with applications.',{exact:true})).toBeVisible()
  await expect(page.getByText('Discard this partial',{exact:true})).toHaveCount(0)
  await expect(page.getByLabel(/Use POSP AI for this reply/)).not.toBeChecked()
  expect(posted).toBe(1)
})

test('admin can compare the local fee baseline with external accounts disabled', async ({page})=>{
  await installSession(page,{isAdmin:true})
  await page.route('**/api/**',route=>route.fulfill({json:{}}))
  await page.route('**/api/admin/ai/overview',route=>route.fulfill({json:{ai:{free_routing:{
    providers:{groq:{eligible:false,remaining_requests:25}},counts:{},events:[],
    shared:{orders:{client:['groq'],admin:[]},attempts:{}}
  }}}}))
  await page.route('**/api/admin/ai/support-check',async route=>{
    expect(route.request().postDataJSON()).toEqual({benchmark_provider:'builtin',role:'client',language:'Hindi'})
    await route.fulfill({json:{provider:'builtin',role:'client',language:'Hindi',model:'posp-knowledge',elapsed_ms:2.5,answer:'सहायता शुल्क ₹73'}})
  })
  await page.goto('/admin/ai-operations')
  await page.getByText('Compare fee answers',{exact:true}).click()
  const group=page.getByRole('group',{name:'Fee check'})
  await expect(group.getByRole('combobox',{name:/Provider/}).locator('option')).toHaveCount(1)
  await group.getByRole('combobox',{name:/Answer language/}).selectOption('Hindi')
  await group.getByRole('button',{name:'Run fee check'}).click()
  await expect(page.getByText('सहायता शुल्क ₹73',{exact:true})).toBeVisible()
  await expect(page.getByText(/client · Hindi · 2.5 ms/)).toBeVisible()
})

test('scholarship search keeps Telugu terms and handles mixed-language punctuation',async({page})=>{
  const date=new Date().toISOString()
  const row={status:'active',source_type:'official',source_name:'Example source',source_url:'https://scholarships.gov.in/',
    provider:'Example',status_evidence:'Applications are open',application_status:'open',source_checked_at:date}
  const items=[{...row,slug:'telugu',id:'1',title:'ఉపకార Degree'},{...row,slug:'other',id:'2',title:'Other Degree'}]
  const feed={items,count:2}
  await page.route('**/data/scholarships.json',route=>route.fulfill({json:feed}))
  await page.route('**/api/scholarships/**',route=>route.fulfill({json:feed}))
  await page.goto('/scholarships')
  const search=page.getByPlaceholder('Search scholarship, provider, course, state or category')
  await search.fill('ఉపకార-degree')
  await expect(page.getByText('1 active scholarship',{exact:true})).toBeVisible()
  await search.fill('छात्रवृत्ति')
  await expect(page.getByText('No active scholarship matches',{exact:true})).toBeVisible()
})


test('notice reader extracts selectable PDF text locally and handles an invalid file',async({page})=>{
  await installSession(page)
  await mockClientWorkspace(page)
  await page.route('**/api/messages/mine',route=>route.fulfill({json:{items:[],ai_enabled:true,ai_local_mode:true}}))
  await page.goto('/messages')
  await page.getByText('Read a public notice on this device',{exact:true}).click()
  const requests=[]
  page.on('request',request=>{
    if(request.method()!=='GET')requests.push(request.url())
  })
  const content='BT /F1 12 Tf 20 100 Td (Documents: PDF fixture only) Tj ET\n'
  const objects=['<</Type/Catalog/Pages 2 0 R>>','<</Type/Pages/Count 1/Kids[3 0 R]>>',
    '<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>',
    '<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>','<</Length '+content.length+'>>\nstream\n'+content+'endstream']
  let pdf='%PDF-1.4\n'
  const offsets=[]
  for(const [i,obj] of objects.entries()){offsets.push(pdf.length);pdf+=(i+1)+' 0 obj\n'+obj+'\nendobj\n'}
  const start=pdf.length
  pdf+='xref\n0 6\n0000000000 65535 f \n'+offsets.map(n=>String(n).padStart(10,'0')+' 00000 n \n').join('')+
    'trailer\n<</Size 6/Root 1 0 R>>\nstartxref\n'+start+'\n%%EOF\n'
  const file=page.getByLabel('Notice file')
  await file.setInputFiles({name:'notice.pdf',mimeType:'application/pdf',buffer:Buffer.from(pdf)})
  await expect(page.getByText('Documents: PDF fixture only',{exact:true})).toBeVisible({timeout:15000})
  await file.setInputFiles({name:'invalid.pdf',mimeType:'application/pdf',buffer:Buffer.from('not a PDF')})
  await expect(page.getByText(/This PDF could not be read/)).toBeVisible()
  await expect(page.getByText('Documents: PDF fixture only',{exact:true})).toHaveCount(0)
  await expect(page.getByLabel('Your message')).toHaveValue('')
  expect(requests).toEqual([])
})


test('malformed public scholarship snapshot cannot hide a valid API listing',async({page})=>{
  let releaseApi
  const waiting = new Promise(resolve=>{ releaseApi=resolve })
  await page.route('**/data/scholarships.json',route=>route.fulfill({json:{error:'feed unavailable'}}))
  await page.route('**/api/scholarships/**',async route=>{
    await waiting
    await route.fulfill({json:{items:[{slug:'fixture',id:'1',title:'Verified fixture award',
      status:'active',source_type:'official',provider:'Example',source_name:'Example',
      source_url:'https://scholarships.gov.in/',status_evidence:'Applications are open',
      application_status:'open',source_checked_at:new Date().toISOString()}],count:1}})
  })
  const snapshotFinished=page.waitForEvent('requestfinished',req=>req.url().endsWith('/data/scholarships.json'))
  try{
    await page.goto('/scholarships')
    await snapshotFinished
  }finally{releaseApi()}
  await expect(page.getByText('Verified fixture award',{exact:true}).first()).toBeVisible()
})


test('fee refresh preserves catalog age and an expired directory fetches new services',async({page})=>{
  const key='psp_service_catalog_v2'
  const start=new Date('2026-09-10T10:00:00Z')
  await page.clock.setFixedTime(start)
  const savedAt=start.getTime()-14*60_000
  await page.addInitScript(({key,savedAt})=>{
    if(!sessionStorage.getItem('seeded-catalog')){
      localStorage.setItem(key,JSON.stringify({saved_at:savedAt,items:[{id:11,name:'Scholarship fixture',category:'Education',price_inr:20}]}))
      sessionStorage.setItem('seeded-catalog','1')
    }
  },{key,savedAt})
  let catalogCalls=0, feeCalls=0
  await page.route('**/api/services',route=>{
    catalogCalls++
    return route.fulfill({json:[{id:12,name:'New certificate fixture',category:'Certificates',price_inr:10}]})
  })
  await page.route('**/api/fees/scholarship-assistance',route=>{
    feeCalls++
    return route.fulfill({json:{price_inr:85}})
  })
  await page.goto('/government-services')
  await expect(page.locator('.directory-card').filter({hasText:'Scholarship fixture'})).toContainText('₹85')
  expect(await page.evaluate(key=>JSON.parse(localStorage.getItem(key)).saved_at,key)).toBe(savedAt)
  expect(catalogCalls).toBe(0)
  const previousFeeCalls=feeCalls
  await page.clock.setFixedTime(new Date(start.getTime()+2*60_000))
  await page.reload()
  await expect(page.getByRole('heading',{name:'New certificate fixture'})).toBeVisible()
  expect(catalogCalls).toBeGreaterThan(0)
  expect(feeCalls).toBe(previousFeeCalls)
})


test('directory distinguishes a stalled catalog from no matches and retries with the search intact',async({page})=>{
  let live=false
  await page.route('**/api/services',route=>live
    ? route.fulfill({json:[{id:55,name:'Recovery certificate',category:'Certificates',price_inr:10}]})
    : route.fulfill({status:503,json:{error:'unavailable'}}))
  let release
  const gate=new Promise(resolve=>{release=resolve})
  await page.route('**/seo-catalog.json',async route=>{
    await gate
    await route.abort().catch(()=>{})
  })
  try{
    await page.goto('/government-services')
    const search=page.getByRole('textbox',{name:'Search Government Services'})
    await search.fill('Recovery')
    await expect(page.getByRole('alert')).toContainText('Services are temporarily unavailable.',{timeout:10000})
    await expect(page.getByRole('heading',{name:'No matching services found'})).toHaveCount(0)
    live=true
    await page.getByRole('button',{name:'Try again'}).click()
    await expect(page.getByRole('heading',{name:'Recovery certificate'})).toBeVisible()
    await expect(search).toHaveValue('Recovery')
    await expect(page.getByRole('alert')).toHaveCount(0)
  }finally{release()}
})


for (const path of ['/login','/admin/login']) {
  test(`failed health check can retry without submitting credentials at ${path}`,async({page})=>{
    let healthCalls=0,loginCalls=0
    let release
    const waiting=new Promise(resolve=>{release=resolve})
    await page.route('**/api/auth/login?probe=connection',async route=>{
      expect(route.request().method()).toBe('OPTIONS')
      expect(route.request().postData()).toBeNull()
      expect(await route.request().headerValue('authorization')).toBeNull()
      expect(await route.request().headerValue('cookie')).toBeNull()
      healthCalls++
      if(healthCalls===1)return route.fulfill({status:503,json:{status:'starting'}})
      await waiting
      return route.fulfill({status:200,body:''})
    })
    await page.route('**/api/auth/login',route=>{
      loginCalls++
      return route.fulfill({status:401,json:{error:'Fixture login declined'}})
    })
    await page.clock.install()
    try {
      await page.goto(path)
      await expect(page.getByRole('status')).toContainText('Could not confirm the server connection')
      await page.getByRole('button',{name:'Retry connection'}).click()
      await expect.poll(()=>healthCalls).toBe(2)
      await page.clock.fastForward(16000)
      const form=page.getByRole('form',{name:path==='/login'?'Login form':'Administrator login form'})
      await form.getByLabel(/email address/i).fill('fixture@example.test')
      await form.locator('input[type=password]').fill('fixture-only')
      await form.locator('button[type=submit]').click()
      await expect(form.getByText(/signing (you )?in securely/i)).toBeVisible()
      expect(healthCalls).toBe(2)
      expect(loginCalls).toBe(0)
    } finally {release()}
    await expect(page.getByRole('alert')).toContainText('Fixture login declined')
    expect(healthCalls).toBe(2)
    expect(loginCalls).toBe(1)
  })
}

test('service search matches Hindi, Telugu and mixed-script catalog terms', async ({page}) => {
  await page.route('**/api/**', route=>route.fulfill({json:[]}))
  await page.route('**/api/services', route=>route.fulfill({json:[
    {id:1,slug:'income',name:'Income certificate',keywords:'आय प्रमाण पत्र, ఆదాయ ధృవీకరణ'},
    {id:2,slug:'birth',name:'Birth certificate',keywords:'जन्म प्रमाण पत्र, జనన ధృవీకరణ'}
  ]}))
  await page.goto('/')
  const panel=page.locator('#service-search')
  const input=panel.getByRole('searchbox')
  for(const [query,name] of [['आय','Income certificate'],['జనన','Birth certificate'],['ఆదాయ certificate','Income certificate']]){
    await input.fill(query)
    await expect(panel.locator('.service-card')).toHaveCount(1)
    await expect(panel.getByRole('link',{name,exact:true})).toBeVisible()
  }
  await input.fill('छात्रवृत्ति certificate')
  await expect(panel.getByRole('heading',{name:/No services found/})).toBeVisible()
  await panel.getByRole('button',{name:'Clear service search'}).click()
  await expect(input).toHaveValue('')
  await expect(panel.locator('.service-card')).toHaveCount(0)
})

test('scholarship filters survive a feed retry and reset together without refetching',async({page})=>{
  let available=false
  let reads=0
  const base={status:'active',source_type:'official',provider:'Example',source_name:'Example',
    status_evidence:'Applications are open',application_status:'open',source_checked_at:new Date().toISOString()}
  const items=[
    {...base,id:'1',slug:'alpha',title:'Alpha award',category:'Merit',region:'Telangana',education_level:'Degree'},
    {...base,id:'2',slug:'beta',title:'Beta award',category:'Research',region:'Kerala',education_level:'PG'},
    {...base,id:'3',slug:'closed',title:'Closed award',application_status:'closed'}
  ]
  const feed=route=>{
    reads++
    return available?route.fulfill({json:{items,count:items.length}}):route.fulfill({status:503,body:''})
  }
  await page.route('**/data/scholarships.json',feed)
  await page.route('**/api/scholarships/**',feed)
  await page.goto('/scholarships')
  const search=page.getByRole('textbox',{name:'Search scholarships'})
  await expect(page.getByRole('alert')).toContainText('temporarily unavailable')
  await search.fill('award')
  await page.getByRole('combobox',{name:'Sort',exact:true}).selectOption('title')
  available=true
  await page.getByRole('button',{name:'Try again'}).click()
  await expect(page.getByText('2 active scholarships',{exact:true})).toBeVisible()
  await expect(search).toHaveValue('award')
  await expect(page.getByRole('combobox',{name:'Sort',exact:true})).toHaveValue('title')
  const baseline=reads
  await page.getByRole('combobox',{name:'Category',exact:true}).selectOption('Merit')
  await page.getByRole('combobox',{name:'Study level',exact:true}).selectOption('Degree')
  await page.getByRole('combobox',{name:'Region',exact:true}).selectOption('Telangana')
  await expect(page.getByRole('heading',{name:'Alpha award'})).toBeVisible()
  await expect(page.getByText('1 active scholarship',{exact:true})).toBeVisible()
  await page.getByRole('combobox',{name:'Region',exact:true}).selectOption('Kerala')
  await expect(page.getByRole('heading',{name:'No active scholarship matches'})).toBeVisible()
  await page.getByRole('button',{name:'Reset filters'}).click()
  await expect(search).toHaveValue('')
  for(const label of ['Category','Study level','Region'])await expect(page.getByRole('combobox',{name:label,exact:true})).toHaveValue('')
  await expect(page.getByRole('combobox',{name:'Sort',exact:true})).toHaveValue('deadline')
  await expect(page.getByText('2 active scholarships',{exact:true})).toBeVisible()
  await expect(page.getByRole('heading',{name:'Closed award'})).toHaveCount(0)
  expect(reads).toBe(baseline)
})

test('admin job sources report a degraded check and its consecutive failures',async({page})=>{
  await installSession(page,{isAdmin:true})
  await page.route('**/api/**',route=>route.fulfill({json:{}}))
  await page.route('**/api/admin/job-sources',route=>route.fulfill({json:{items:[{
    key:'fixture',name:'Fixture board',listing_url:'https://example.gov.in/',
    last_sync_status:'degraded',consecutive_failures:2,last_successful_sync_at:'2026-11-19T10:00:00Z'
  }]}}))
  await page.goto('/admin/jobs')
  const board=page.locator('.job-source-health article').filter({hasText:'Fixture board'})
  await expect(board).toContainText('Check degraded')
  await expect(board).toContainText('2 consecutive failures')
  await expect(board.locator('.healthy')).toHaveCount(0)
})
