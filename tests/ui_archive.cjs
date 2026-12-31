// Node + jsdom 26: run against trusted synthetic archive verification HTML.
const fs=require('node:fs'),assert=require('node:assert/strict'),{JSDOM}=require('jsdom');
const html=fs.readFileSync(process.argv[2],'utf8'),dom=new JSDOM(html,{runScripts:'dangerously'});
const d=dom.window.document,$=id=>d.getElementById(id),r=JSON.parse($('data').textContent);
assert.match($('status').textContent,new RegExp(r.status));
assert.equal($('files').children.length,Math.min(35,r.files.length));
for(const status of ['matching','missing','mismatched']){
 $('filter').value=status;$('filter').onchange();
 assert.equal($('files').children.length,Math.min(35,r.files.filter(f=>f.status===status).length));
}
$('reset').click();
$('snapshot').value='0';$('snapshot').onchange();
const snapshot=r.snapshots[0];
assert.match($('snapshotDetail').textContent,/plan.*execution.*observed/s);
assert.equal($('files').children.length,new Set([snapshot.plan,snapshot.execution,snapshot.observed]).size);
$('query').value=snapshot.observed;$('query').oninput();
assert.equal($('files').children.length,1);
$('files').querySelector('button').click();
assert.match($('detail').textContent,/Expected SHA-256/);
assert.match($('detail').textContent,/Actual SHA-256/);
assert.ok($('detail').textContent.includes(r.files.find(f=>f.path===snapshot.observed).expected_sha256));
dom.window.close();
const unsafe=JSON.parse(JSON.stringify(r));
unsafe.files[0].path='</script><img src=x onerror=alert(1)>';
const modified=html.replace(/(<script id="data" type="application\/json">).*?(<\/script>)/,(_,a,b)=>a+JSON.stringify(unsafe).replaceAll('<','\\u003c')+b);
const test=new JSDOM(modified,{runScripts:'dangerously'});
assert.equal(test.window.document.querySelectorAll('img').length,0);
assert.match(test.window.document.getElementById('files').textContent,/img src=x/);
test.window.close();console.log('Archive verification UI OK');
