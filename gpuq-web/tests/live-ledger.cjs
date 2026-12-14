// Run only against a disposable sandbox. Keep the page open while another client submits.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const assert=require('node:assert/strict')
const base=process.env.TEST_URL || 'http://127.0.0.1:5198'
async function main(){
  const api=base+'/api/v2/'
  assert.equal((await (await fetch(api+'capabilities')).json()).mode,'sandbox')
  const project='live-test-'+Date.now(),protocol='live-test'
  async function post(path,body){
    const res=await fetch(api+path,{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':require('node:crypto').randomUUID()},body:JSON.stringify({project,protocol,...body})})
    const text=await res.text()
    assert(res.ok,text)
    return JSON.parse(text)
  }
  const sample=await (await fetch(api+'example')).json()
  const plan={...sample,project,protocol,experiment:'field sweep',stages:{measure:{command:'true',when:'manual'}}}
  const a=await post('runs',{...plan,matrix:{dataset:['north'],method:['A']}})
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_BIN,args:['--no-sandbox']})
  try{
    const page=await browser.newPage({locale:'zh-CN'}),errors=[]
    page.on('pageerror',e=>errors.push(String(e)))
    await page.goto(base+'/#/experiments?project='+project+'&protocol='+protocol)
    await page.getByRole('combobox',{name:'Language / 语言'}).selectOption('zh')
    const grid=page.locator('.progress-grid table'),sel=page.locator('.experiment-picker')
    async function chooseExperiment(name){
      await sel.click()
      await page.locator('.experiment-menu [role=option]').filter({hasText:name}).click()
    }
    await grid.getByText('north',{exact:true}).waitFor()
    const b=await post('runs',{...plan,matrix:{dataset:['south'],method:['B']}})
    await grid.getByText('south',{exact:true}).waitFor()
    assert.equal(await grid.locator('tbody tr').count(),2)
    assert.equal(await grid.locator('td button').count(),2)
    assert.equal(await grid.getByText('—',{exact:true}).count(),2)
    await post('runs',{...plan,matrix:{dataset:['north'],method:['A']}})
    await page.getByText(/重复组合 2/).first().waitFor({state:'attached'})
    await page.getByText('阶段明细',{exact:true}).click()
    await page.waitForFunction(()=>document.querySelectorAll('.ledger .el-table__body tr.el-table__row').length===3)
    await page.getByText('指标汇总',{exact:true}).click()
    await page.waitForFunction(()=>document.querySelectorAll('.ledger .el-table__body tr.el-table__row').length===3)
    await chooseExperiment('field sweep')
    await page.locator('.versions summary').click();await page.getByLabel('历史版本',{exact:true}).selectOption(String(a.id));await page.getByText('实验矩阵',{exact:true}).click()
    await page.waitForFunction(()=>document.querySelectorAll('.progress-grid tbody tr').length===1)
    assert(!await grid.getByText('south').count())
    const snap={experiment:'sensor report',snapshot:{source:'project/results',as_of:'2026-01-01T00:00:00Z'},
      matrix:{sensor:['north'],task:['acc']},cells:[{at:['north','acc'],state:'completed',metrics:{score:1}}]}
    const one=await post('import',snap)
    await chooseExperiment('sensor report')
    await sel.getByText('已完成',{exact:true}).waitFor()
    await grid.getByText('acc',{exact:true}).waitFor()
    await post('import',{...snap,snapshot:{...snap.snapshot,as_of:'2026-01-02T00:00:00Z'},matrix:{sensor:['north','south'],task:['acc','latency']}})
    await grid.getByText('latency',{exact:true}).waitFor()
    await sel.getByText('未完成',{exact:true}).waitFor()
    await page.locator('.versions summary').click();await page.getByLabel('历史版本',{exact:true}).selectOption(String(one.id))
    await page.waitForFunction(()=>!document.querySelector('.progress-grid table')?.textContent.includes('latency'))
    await post('import',{experiment:'native plots',metrics:{'test/first':1}})
    assert.equal(await sel.locator('.marker').count(),0)
    await chooseExperiment('native plots')
    await page.getByRole('button',{name:'TensorBoard',exact:true}).click()
    const board=page.frameLocator('iframe.native-board')
    await board.getByText('/first',{exact:true}).first().waitFor()
    const scope=await page.locator('iframe.native-board').getAttribute('src')
    await post('import',{experiment:'native plots',metrics:{'test/second':2}})
    await board.getByText('/second',{exact:true}).first().waitFor({timeout:85000})
    assert.equal(await page.locator('iframe.native-board').getAttribute('src'),scope)
    assert.equal(errors.length,0,JSON.stringify(errors))
    console.log('PASS automatic new rows, columns, sparse cells, repeat slices, stage and summary, pinned history, live publication, native TensorBoard reload',a.id,b.id)
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
