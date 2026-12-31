// Run only against the locally generated clean → wrong-plate demo.
const {JSDOM}=require('jsdom'),assert=require('node:assert/strict');
const dom=new JSDOM(require('node:fs').readFileSync(process.argv[2],'utf8'),{runScripts:'dangerously'});
const d=dom.window.document;
function filter(id,value,type){
 const el=d.getElementById(id);
 el.value=value;
 el.dispatchEvent(new dom.window.Event(type));
 return d.getElementById('shown').textContent;
}
assert.equal(filter('role','observed','change'),'2 shown');
assert.equal(filter('query','P2','input'),'1 shown');
assert.equal(filter('role','execution','change'),'0 shown');
dom.window.close();
