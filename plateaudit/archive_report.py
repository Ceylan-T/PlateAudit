"""Render saved archive fixity evidence without opening any source files."""
import json


def render_html(report):
    data = json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    data = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return TEMPLATE.replace("__REPORT__", data)


TEMPLATE = r"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>PlateAudit · Archive integrity</title>
<style>
*{box-sizing:border-box}:root{--ink:#152d37;--quiet:#526774;--line:#d9e3e5;--accent:#07675e;--warn:#913d19}
body{margin:0;background:#eef4f3;color:var(--ink);font:15px/1.5 system-ui,sans-serif}header{background:#18353b;color:white;padding:18px 4%;font-weight:700}header span{font:12px monospace;color:#a6e0d4;margin-left:12px}main{max-width:1450px;margin:auto;padding:24px 4%}h1,h2,h3,p{margin:0 0 10px}h1{font-size:clamp(25px,4vw,36px);letter-spacing:-1px}h2{font-size:18px}h3{font-size:14px}
.panel{background:white;border:1px solid var(--line);padding:17px;border-radius:11px;min-width:0;overflow-wrap:anywhere;margin:12px 0}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:10px 0}.card{padding:10px;border-radius:8px;background:#f5f9f8;border:1px solid var(--line);overflow-wrap:anywhere}.card b{display:block;font-size:23px;color:var(--accent)}.muted{font-size:13px;color:var(--quiet)}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.tag{display:inline-block;padding:3px 8px;background:#dff3e9;color:var(--accent);border-radius:5px;font-size:12px;font-weight:650}.warn{background:#ffede0;color:var(--warn)}
button,input,select{font:inherit;padding:7px 10px;background:white;border:1px solid #b8ccca;border-radius:6px;color:inherit;max-width:100%}button{font-weight:600;cursor:pointer}button:hover{border-color:var(--accent)}button:disabled{opacity:.45;cursor:default}label{font-size:12px;color:var(--quiet)}label input,label select{display:block;width:100%;margin:3px 0 8px}.grid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(250px,1fr);gap:14px;align-items:start}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;text-align:left;font-size:13px}th,td{padding:9px 6px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}th{color:var(--quiet);background:#f2f6f6}td button{border:0;padding:3px;background:none;text-align:left;overflow-wrap:anywhere;color:#125e62}.selected{background:#e8f6ee}pre{font:12px/1.6 monospace;white-space:pre-wrap;overflow-wrap:anywhere;max-height:350px;overflow:auto;background:#edf4f4;padding:12px;border-radius:7px}dl{margin:0}dt{font-size:12px;color:var(--quiet);margin:8px 0 2px}dd{margin:0;overflow-wrap:anywhere}.bar{display:flex;height:15px;background:#edf1f1;border-radius:6px;overflow:hidden}.matching{background:#16806e}.missing{background:#d69232}.mismatched{background:#b95c49}[hidden]{display:none!important}
@media(max-width:850px){.grid{grid-template-columns:1fr}}
</style>
<header>◇ PlateAudit <span>ARCHIVE FIXITY / OFFLINE</span></header><main>
<h1>Archive integrity review</h1><p>Compare recorded sizes and SHA-256 digests with the archive verification observations.</p><p class="muted">Matching bytes establish fixity relative to the supplied archive manifest at verification time. They do not establish authenticity, CSV validity, scientific quality, or that an unlisted file is safe. Unlisted files are outside this check.</p>
<section class="panel"><h2>Verification summary</h2><div id="status" class="row"></div><div id="cards" class="cards"></div><div id="bar" class="bar" role="img" aria-label="File status counts"></div></section>
<section class="panel"><h2>Snapshot groups</h2><p class="muted">Select a snapshot to filter the file evidence to its plan, execution and observations. Snapshots may share files.</p><div class="row"><label>Snapshot selection<select id="snapshot"><option value="">All snapshots</option></select></label></div><div id="snapshotDetail"></div></section>
<div class="grid"><section class="panel"><h2>Archive files</h2>
<div class="row"><label>Status<select id="filter"><option value="">All files</option><option value="matching">Matching</option><option value="missing">Missing</option><option value="mismatched">Mismatched</option></select></label><label>Search exact path text (case insensitive)<input id="query" type="search"></label><button id="reset">Clear filters</button></div>
<div class="row"><button id="prev">Previous</button><span id="counter" class="muted"></span><button id="next">Next</button></div>
<div class="scroll"><table><thead><tr><th>Archive-relative path</th><th>Status</th><th>Expected bytes</th><th>Actual bytes</th></tr></thead><tbody id="files"></tbody></table></div>
<p id="empty" class="muted" hidden>No matching files.</p></section><aside id="detail" class="panel" aria-label="File digest evidence"></aside></div>
<details class="panel"><summary>Complete verification metadata</summary><pre id="raw"></pre></details>
<p class="muted">No CSV contents, external assets or network requests. This report contains archive-relative paths and file digests; review before sharing.</p></main>
<script id="data" type="application/json">__REPORT__</script>
<script>
'use strict';
const $=id=>document.getElementById(id),data=JSON.parse($('data').textContent);
function add(p,t,v='',c=''){const e=document.createElement(t);e.className=c;e.textContent=v;p.append(e);return e}
const box=(p,c='')=>add(p,'div','',c);
const exact=x=>x==null?'Not available':String(x);
const badge=(p,status)=>add(p,'span',status,'tag '+(status==='matching'?'':'warn'));
const types=['matching','missing','mismatched'];
let page=0,chosen=null;
badge($('status'),data.status);
add($('status'),'span',data.snapshots.length+' snapshot groups · '+data.files.length+' listed files','muted');
for(const status of types){
 const b=add($('cards'),'button','','card');b.style.textAlign='left';
 add(b,'div',status,'muted');add(b,'b',exact(data.counts[status]));
 b.onclick=()=>{$('filter').value=$('filter').value===status?'':status;page=0;render()};
 const part=box($('bar'),status);part.style.width=(data.files.length?100*data.counts[status]/data.files.length:0)+'%';
}
data.snapshots.forEach((snapshot,i)=>{
 const option=add($('snapshot'),'option','Snapshot '+snapshot.position+' · '+snapshot.status);option.value=String(i);
});
function snapshotPaths(snapshot){
 return [snapshot.plan,snapshot.execution,snapshot.observed];
}
function selectedSnapshot(){return $('snapshot').value===''?null:data.snapshots[Number($('snapshot').value)]}
function snapshotDetails(){
 const p=$('snapshotDetail');p.replaceChildren();const snapshot=selectedSnapshot();
 if(!snapshot){add(p,'p','All snapshot groups included.','muted');return}
 badge(p,snapshot.status);
 for(const k of ['plan','execution','observed']){
   const card=box(p,'card');add(card,'small',k);add(card,'p',exact(snapshot[k]));
   const file=data.files.find(f=>f.path===snapshot[k]);
   if(file){badge(card,file.status);add(card,'button','Inspect file').onclick=()=>{
     $('filter').value='';$('query').value=file.path;page=0;render();chosen=file;detail();
   }}
 }
}
function detail(){
 const p=$('detail');p.replaceChildren();add(p,'h2','File digest evidence');
 if(!chosen){add(p,'p','Select a matching file to inspect.','muted');return}
 badge(p,chosen.status);add(p,'p',chosen.path);
 const dl=add(p,'dl');
 for(const [label,val] of [['Expected size (bytes)',chosen.expected_size],['Actual size (bytes)',chosen.actual_size],['Expected SHA-256',chosen.expected_sha256],['Actual SHA-256',chosen.actual_sha256]]){
   add(dl,'dt',label);add(dl,'dd',exact(val));
 }
}
function render(){
 snapshotDetails();
 const s=selectedSnapshot(),paths=s?snapshotPaths(s):null,q=$('query').value.toLowerCase();
 const list=data.files.filter(f=>(!paths||paths.includes(f.path))&&(!$('filter').value||f.status===$('filter').value)&&f.path.toLowerCase().includes(q));
 const size=35,max=Math.max(0,Math.ceil(list.length/size)-1);page=Math.min(page,max);
 $('counter').textContent=list.length?(page*size+1)+'–'+Math.min((page+1)*size,list.length)+' / '+list.length+' files':'0 matching files';
 $('prev').disabled=page===0;$('next').disabled=page===max;
 const visible=list.slice(page*size,(page+1)*size);
 if(!visible.includes(chosen))chosen=visible[0]||null;
 const rows=$('files');rows.replaceChildren();$('empty').hidden=!!visible.length;
 for(const f of visible){
   const tr=add(rows,'tr','',f===chosen?'selected':'');
   add(add(tr,'td'),'button',f.path).onclick=()=>{chosen=f;for(const row of rows.children)row.classList.toggle('selected',row===tr);detail()};
   badge(add(tr,'td'),f.status);add(tr,'td',exact(f.expected_size));add(tr,'td',exact(f.actual_size));
 }
 detail();
}
$('snapshot').onchange=$('filter').onchange=$('query').oninput=()=>{page=0;render()};
$('reset').onclick=()=>{$('snapshot').value='';$('filter').value='';$('query').value='';page=0;render()};
$('prev').onclick=()=>{page--;render()};$('next').onclick=()=>{page++;render()};
$('raw').textContent=JSON.stringify(data,null,2);render();
</script></html>"""
