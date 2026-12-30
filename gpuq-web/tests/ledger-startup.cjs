// A blocked comparison menu must not hold up rendering a selected experiment.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright')
const assert=require('node:assert/strict')
async function main(){
  const base=process.env.TEST_URL
  const get=async path=>(await fetch(base+'/api/v2/'+path)).json()
  assert.equal((await get('capabilities')).mode,'sandbox')
  const project='first-load-'+Date.now(),protocol='startup'
  const plan={...await get('example'),project,protocol,experiment:'menu latency',
    matrix:{dataset:['visible-before-menu'],method:['test']},stages:{validate:{command:'true',when:'manual'}}}
  const result=await fetch(base+'/api/v2/runs',{method:'POST',headers:{'Content-Type':'application/json',
    'Idempotency-Key':project},body:JSON.stringify(plan)})
  assert(result.ok)
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_BIN,args:['--no-sandbox']})
  try{
    for(const mode of ['link','saved','first','invalid']){
      const page=await browser.newPage()
      const errors=[]
      page.on('pageerror',e=>errors.push(e.message))
      page.setDefaultTimeout(12000)
      const pref=JSON.stringify([project,protocol])
      if(mode==='saved'||mode==='invalid')await page.addInitScript(value=>localStorage.setItem('gpuq.v2.lastComparison',value),pref)
      let release,blocked=false
      const gate=new Promise(done=>release=done)
      await page.route('**/api/v2/groups?activity=1',async r=>{
        blocked=true
        await gate
        await r.continue().catch(()=>{})
      })
      const loaded=page.waitForResponse(r=>r.url().includes('/api/v2/groups?activity=1'))
      const grid=page.locator('.progress-grid table').getByText('visible-before-menu',{exact:true})
      try{
        const args=mode==='link'||mode==='invalid'?'?project='+(mode==='invalid'?'removed':project)+'&protocol='+protocol:''
        await page.goto(base+'/#/experiments'+args)
        if(mode!=='invalid')await grid.waitFor()
        else await page.waitForResponse(r=>r.url().includes('/api/v2/ledger?')&&r.url().includes('removed'))
        assert(blocked)
      }finally{release()}
      await loaded
      await grid.waitFor()
      await page.waitForFunction(v=>localStorage.getItem('gpuq.v2.lastComparison')===v,pref)
      assert.deepEqual(errors,[])
      await page.close()
    }
    console.log('PASS delayed activity index, linked and remembered scopes, initial visit and removed link fallback')
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
