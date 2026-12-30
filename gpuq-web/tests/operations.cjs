// Run only against a disposable sandbox.
const assert=require('node:assert/strict')
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
async function main(){
  const base=process.env.TEST_URL
  const json=async (route,opts)=>{const r=await fetch(base+route,opts);assert(r.ok,route+' '+r.status);return r.json()}
  assert.equal((await json('/api/v2/capabilities')).mode,'sandbox')
  const cli=(...args)=>JSON.parse(execFileSync(path.resolve(__dirname,'../scripts/gpuq-web'),
    ['--api-url',base,...args.map(String)],{timeout:12000,encoding:'utf-8'}))
  const cursor=cli('changes').revision
  const key='check-'+Date.now()
  const spec=['submit','--key',key,'--agent','codex','--queue',key,'--server','cedar-02','--gpus','all',
      '--cwd','/workspace','--name',key,'--command','true','--launch-hold','600','--json']
  const id=cli(...spec).id
  assert.equal(cli(...spec).id,id)
  assert.equal(cli('job-lookup',key).id,id)
  const change=cli('watch','--project',key,'--since',cursor,'--once')
  assert.deepEqual(change.events.map(e=>e.status),['queued'])
  await json('/api/jobs/'+id+'/pause',{method:'POST'})
  assert.equal(cli('changes','--since',change.revision,'--project',key).events[0].status,'paused')
  const compat=cli('compat','--job',id,'--json')
  assert.deepEqual(compat.compatible,['cedar-02'])
  assert.equal(cli('usage','--days','1','--json').days,1)
  assert(Array.isArray(cli('recovery','--json').items))
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_BIN,args:['--no-sandbox']})
  try{
    const p=await browser.newPage({viewport:{width:1410,height:960}})
    p.setDefaultTimeout(10000)
    const errors=[]
    p.on('pageerror',err=>errors.push(String(err)))
    p.on('response',r=>{if(r.status()>=500)errors.push(r.url())})
    const screen=async name=>{
      if(process.env.OPS_PREVIEW)await p.screenshot({path:path.join(process.env.OPS_PREVIEW,name+'.png')})
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1))
    }
    await p.goto(base)
    await p.locator('.language-switch').selectOption('zh')
    for(const [width,height] of [[1410,960],[393,852]]){
      await p.setViewportSize({width,height})
      await p.goto(base+'/#/analysis')
      await p.locator('.heat button').first().click()
      await p.locator('.ops').getByText('GPUQ 占用',{exact:true}).click()
      await p.locator('.ops').getByText('Agent',{exact:true}).click()
      await p.getByLabel('搜索用量明细').fill('no-matching-agent-12345')
      assert.equal(await p.locator('.breakdown tbody tr').count(),0)
      await p.getByLabel('搜索用量明细').fill('')
      assert(await p.locator('.breakdown th').first().evaluate(e=>e.clientWidth>80))
      await screen('analysis-'+width)
      await p.goto(base+'/#/recovery')
      await p.locator('.ops input').fill(key)
      await p.locator('.ops .kpis strong').first().waitFor()
      await screen('recovery-'+width)
      await p.goto(base+'/#/jobs/'+id)
      await p.locator('.compat button').click()
      await p.locator('.compat p').filter({hasText:'核验通过'}).waitFor()
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
  console.log('PASS idempotent agent submit, lookup, project cursor, watch, pause, compatibility, resources and recovery on desktop and phone')
}
main().catch(e=>{console.error(e);process.exitCode=1})
