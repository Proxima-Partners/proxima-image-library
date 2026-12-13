const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = name => fs.readFileSync(require('node:path').join(__dirname, '../../templates', name + '.html'), 'utf8');
function between(s,start,end){return s.slice(s.indexOf(start),s.indexOf(end,s.indexOf(start)));}
function elements(){
 const map = new Map();
 const get = id => {
  if (!map.has(id)) {
   const classes=new Set();let html='';
   const el={style:{},value:'',disabled:false,textContent:'',hidden:false,dataset:{},
    classList:{add:v=>classes.add(v),remove:v=>classes.delete(v),contains:v=>classes.has(v),toggle:()=>{}},
    querySelectorAll:()=>[],addEventListener:()=>{},setAttribute:()=>{},focus:()=>{},
   };
   Object.defineProperty(el,'innerHTML',{get:()=>html,set:v=>{html=v;if(id==='image-size'||id==='image-format'){el.value=(v.match(/<option value="([^"]+)"(?! disabled)/)||[])[1]||'';}}});
   map.set(id,el);
  }
  return map.get(id);
 };
 return {getElementById:get,activeElement:{focus:()=>{}},map};
}
const tick=()=>new Promise(r=>setImmediate(r));
const ok=data=>({ok:true,json:async()=>data});

test('search preserves its query and rerenders after delayed startup',async()=>{
 const s=source('index'),doc=elements();let finish,render=[];
 const context=vm.createContext({document:doc,fetch:async url=>url==='/api/images'?new Promise(r=>finish=()=>r(ok({images:[{id:'A'}]}))):ok({folders:[],tags:[]}),renderGrid:()=>render.push(context.libraryState),renderFolders:()=>{},renderTagStrip:()=>{},renderCategoryTiles:()=>{},renderRecentStrip:()=>{},libraryState:'loading',allImages:[],allFolders:[],allTags:[],searchQ:'known image'});
 vm.runInContext(between(s,'  async function loadLibrary()', '  // Refresh on opening'),context);
 await tick();assert.equal(context.libraryState,'loading');finish();await tick();await tick();
 assert.equal(context.libraryState,'ready');assert.equal(context.searchQ,'known image');assert.equal(context.allImages[0].id,'A');assert.equal(render.at(-1),'ready');
});

test('loading and failed search cannot claim no matches or suggest stock',()=>{
 const s=source('index'),document=elements();
 const context=vm.createContext({document,libraryState:'loading',loadLibrary:()=>{}});
 vm.runInContext(between(s,'  function renderGrid()',"  document.getElementById('grid-load-more')"),context);
 context.renderGrid();assert.match(document.getElementById('grid').innerHTML,/Searching the library/);assert.doesNotMatch(document.getElementById('grid').innerHTML,/No images|stock/);
 context.libraryState='error';context.loadLibrary=()=>{};context.renderGrid();assert.match(document.getElementById('grid').innerHTML,/Your search has been kept/);
});

test('late details cannot replace the selected photo or its download',async()=>{
 const s=source('index'),document=elements(),pending=new Map();
 const ctx=vm.createContext({document,currentImage:null,detailRequest:0,detailReturnFocus:null,renditionOptions:[],chosenDownload:null,
 fetch:url=>new Promise(resolve=>pending.set(url,resolve)),esc:String,
 });
 vm.runInContext(between(s,'  function openDetail(img)',"  document.getElementById('image-size').addEventListener"),ctx);
 const a={id:'A',filename:'A.jpg',location:'A'},b={id:'B',filename:'B.jpg',location:'B'};
 ctx.openDetail(a);ctx.openDetail(b);
 pending.get('/api/image-info?path=B')(ok({width:500,height:300}));
 pending.get('/api/image/variations?path=B')(ok({variations:[{key:'standard',width:500,height:300,format:'webp',fileSize:'20 KB',downloads:[{label:'WEBP',url:'/B.webp'},{label:'PNG',url:'/B.png'}]}],source:{sourceUrl:'https://example.test/B',provider:'B'}}));await tick();await tick();
 pending.get('/api/image-info?path=A')(ok({width:9999,height:9999}));
 pending.get('/api/image/variations?path=A')(ok({variations:[{key:'standard',downloads:[{label:'WEBP',url:'/A.webp'}]}],source:{sourceUrl:'https://example.test/A'}}));await tick();await tick();
 assert.equal(ctx.chosenDownload.url,'/B.webp');assert.match(document.getElementById('detail-dims').textContent,/500/);assert.doesNotMatch(document.getElementById('detail-source').innerHTML,/example.test\/A/);
 document.getElementById('image-format').value='PNG';ctx.updateRenditionDownload();assert.equal(ctx.chosenDownload.url,'/B.png');assert.doesNotMatch(document.getElementById('rendition-message').textContent,/20 KB/);
});

test('Original locks source format, while Standard can switch PNG and WebP',()=>{
 const s=source('index'),document=elements();
 const ctx=vm.createContext({document,esc:String,renditionOptions:[{key:'original',width:3200,height:2100,format:'jpeg',fileSize:'4 MB',downloads:[{label:'JPG',url:'/original.jpg'}]}],chosenDownload:null});
 vm.runInContext(between(s,'  function updateRenditionFormats()',"  document.getElementById('image-size').addEventListener"),ctx);
 document.getElementById('image-size').value='original';ctx.updateRenditionFormats();
 assert.equal(document.getElementById('image-format').disabled,true);assert.equal(ctx.chosenDownload.url,'/original.jpg');assert.match(document.getElementById('rendition-message').textContent,/Original format is unchanged/);
});

test('upload accounts for unsupported files and retains two same-name photos',()=>{
 const s=source('upload');let rendered=0,skipped=[];
 const ctx=vm.createContext({selectedFiles:[],ALLOWED_EXTS:new Set(['.jpg']),renderFileList:()=>rendered++,resultsPane:{style:{}},resultsEl:{appendChild:()=>{}},createResultCard:name=>({el:{},setStatus:status=>skipped.push([name,status]),appendLog:()=>{}})});
 vm.runInContext(between(s,'  function addFiles(files)','  function renderFileList()'),ctx);
 const a={name:'Photo.jpg',size:1},b={name:'Photo.jpg',size:2};ctx.addFiles([a,b,{name:'Schedule.pdf'}]);
 assert.equal(ctx.selectedFiles.length,2);assert.deepEqual(skipped,[['Schedule.pdf','skipped']]);ctx.removeFile(a);assert.equal(ctx.selectedFiles.length,1);assert.equal(ctx.selectedFiles[0],b);
});

test('review allows only one in-flight decision and sends its previous status',async()=>{
 const s=source('review'),document=elements();let finish,calls=0,payload;
 const ctx=vm.createContext({document,saving:new Set(),items:[{id:'A',status:'pending-review',alt_text:'Original'}],showToast:()=>{},updateCount:()=>{},fetch:async(url,init)=>{calls++;payload=JSON.parse(init.body);return new Promise(r=>finish=r);}});
 document.getElementById('alt-0').value='Edited alt text';
 vm.runInContext(between(s,'  async function doAction(idx, status)','  function updateCount()'),ctx);
 const first=ctx.doAction(0,'approved');await ctx.doAction(0,'rejected');assert.equal(calls,1);assert.equal(payload.expected_status,'pending-review');assert.equal(payload.alt_text,'Edited alt text');
 finish({ok:false,status:409});await first;assert.match(document.getElementById('saving-0').textContent,/changed in another session/);assert.equal(document.getElementById('alt-0').value,'Edited alt text');assert.equal(ctx.saving.size,0);
});
