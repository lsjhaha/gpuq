// Browser regression against a built frontend. All job rows and API calls are local fixtures.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
const dist=path.resolve(__dirname,'../web/dist')

async function main(){
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_BIN,args:['--no-sandbox']})
  try {
    const page=await browser.newPage({viewport:{width:1280,height:880}})
    const errors=[]
    page.on('pageerror',err=>errors.push(err.message))
    let sample=0,fail=false
    const job=(id,extra={})=>({id,name:'vision/transfer/ResNet-50/seed-7',command:'python train.py --seed 7',
      server_name:'atlas-01',queue:'experiments',priority:2,gpus:'0,1',status:'running',started_at:'2026-06-12T08:00:00',
      activity:{gpu_util:sample,runtime_seconds:90},...extra})
    await page.route('**/*',async route=>{
      const url=new URL(route.request().url())
      if(!url.pathname.startsWith('/api/')){
        return route.fulfill({path:path.join(dist,url.pathname==='/'?'index.html':url.pathname)})
      }
      if(url.pathname==='/api/jobs'){
        if(!url.searchParams.has('envelope'))return route.fulfill({json:[job(6,{status:'completed',activity:null})]})
        if(fail)return route.fulfill({status:503,json:{}})
        if(url.searchParams.has('cursor'))return route.fulfill({json:{items:[job(1)],next_cursor:null}})
        const items=[job(5,{cpu_only:true,gpus:'',activity:{gpu_util:null,runtime_seconds:70}}),
          job(4,{activity:{gpu_util:100,runtime_seconds:140}}),job(3,{activity:null}),
          job(2,{status:'queued',started_at:null,wait_reason:{message:'Waiting for two GPUs'}})]
        return route.fulfill({json:{items,next_cursor:2}})
      }
      return route.fulfill({json:url.pathname==='/api/v2/queue'?{total:1,oldest:[]}:[]})
    })
    await page.goto('http://127.0.0.1:5182/#/jobs')
    const table=page.locator('.job-table')
    await table.locator('tbody tr').nth(5).waitFor()
    assert.doesNotMatch(await table.innerText(),/\?%|null%|undefined/)
    assert.deepEqual(await table.locator('.gpu-meter').allTextContents().then(v=>v.map(s=>s.trim())),['100%','0%'])
    assert.match(await table.innerText(),/CPU only/)
    assert.match(await table.innerText(),/No sample yet/)
    await page.locator('.pill-running').click()
    assert.equal(await table.locator('tbody tr').count(),4)
    await page.locator('.pill-queued').click()
    await table.locator('.more').click()
    await page.getByRole('menuitem',{name:'Start',exact:true}).waitFor({timeout:3000})
    await page.keyboard.press('Escape')
    await page.locator('.pill-all').click()
    for(const lang of ['en','zh']){
      await page.locator('.language-switch').selectOption(lang)
      for(const width of [1920,1440,1280,1210,1100,1024,768,390,320]){
        await page.setViewportSize({width,height:900})
        await page.waitForTimeout(100)
        const problems=await table.evaluate(t=>{
          const bounds=t.getBoundingClientRect()
          const result=[]
          for(const a of t.querySelectorAll('.action-row a,.more')){if(a.offsetHeight>29) result.push('wrapped action')}
          if(bounds.right>innerWidth+1||t.parentElement.scrollWidth>t.parentElement.clientWidth+1)result.push('table')
          for (const badge of t.querySelectorAll('.status-badge')) {
            if(badge.textContent.trim()==='Completed' && badge.getBoundingClientRect().height>29)result.push('split status')
          }
          for(const td of t.querySelectorAll('th,td')){
            if(td.scrollWidth>td.clientWidth+1)result.push(td.className)
            if(td.getBoundingClientRect().right>bounds.right+1)result.push('outside '+td.className)
          }
          return result
        })
        assert.deepEqual(problems,[],lang+' '+width+' '+JSON.stringify(problems))
      }
    }
    // Tab focus triggers the same refresh as the timer. Failed refreshes keep the previous rows.
    fail=true
    await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')))
    await page.locator('.pool-error').waitFor()
    assert.equal(await table.locator('tbody tr').count(),6)
    fail=false
    sample=37
    await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')))
    await table.getByText('37%',{exact:true}).waitFor()
    assert.deepEqual(errors,[])
    console.log('PASS activity, pagination, filters, actions, refresh recovery, EN/ZH at nine widths')
  } finally {await browser.close()}
}
main().catch(err=>{console.error(err);process.exit(1)})
