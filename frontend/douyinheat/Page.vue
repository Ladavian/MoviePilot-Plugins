<script setup>
import {ref,onMounted,computed} from 'vue'
const props=defineProps(['full','api','pluginId','sourcePluginId'])
const emit=defineEmits(['switch','close','action'])
const board=ref({rows:[]}),busy=ref(false),error=ref(''),kind=ref('tv'), history=ref(false)
const day=ref(false)
const sourceTime=computed(()=>board.value.rows.find(r=>r.kind===kind.value)?.time)
const rows=computed(()=>history.value?(board.value.history||[]):(day.value?(board.value.day||[]):board.value.rows).filter(r=>r.kind===kind.value))
async function load(preview=false){
 busy.value=true
 error.value=''
 try{
  const path='plugin/'+props.pluginId+'/'
  const res=preview?await props.api.post(path+'preview',{}):await props.api.get(path+'board')
  const data=res?.rows?res:res?.data
  if(!Array.isArray(data?.rows))throw Error()
  board.value=data
  if(!data.rows.some(r=>r.kind===kind.value)&&data.rows.length)kind.value=data.rows[0].kind
 }catch{error.value='读取失败，请稍后刷新或查看 MP 日志。'}
 finally{busy.value=false}
}
const heat=n=>n>=10000?(n/10000).toFixed(1)+'万':n.toLocaleString()
onMounted(async()=>{
 await load()
 if(board.value.enabled && board.value.configured && !board.value.time) await load(true)
})
</script>
<template>
<section class="heat">
 <header>
  <div><h2>抖音影视热度榜</h2><small>订阅依据 · {{board.use_day?"本地日榜":"周榜"}} {{board.time?' · 最近检查 '+board.time:''}}</small></div>
  <button v-if="!full" @click="emit('switch')">设置</button>
  <button class="active" :disabled="busy||!board.enabled" @click="load(true)">{{busy?'正在检查…':'刷新预览'}}</button>
 </header>
 <p v-if="error">{{error}} <button @click="load()">重试</button></p>
 <p v-else-if="board.enabled===false">插件未开启，请在插件设置中打开「启用插件」。</p>
 <p v-else-if="board.configured===false">请在插件设置中填写具有 discovery.ent 权限的抖音应用凭据。</p>
 <p v-for="e in board.errors" :key="e">{{e}}</p>
 <nav>
  <select v-if="!history" v-model="day" aria-label="榜单周期"><option :value="false">周榜</option><option :value="true">本地日榜</option></select>
  <button v-for="(name,k) in {tv:'剧集榜',movie:'电影榜'}" :key="k" :class="{active:!history&&k===kind}" @click="kind=k;history=false">{{name}}</button>
  <button :class="{active:history}" @click="history=true">订阅记录</button>
  <small v-if="rows.length&&!history">{{rows[0].time||''}} · 热度 ≥ {{heat(rows[0].threshold)}} · {{rows.filter(r=>r.hot>=r.threshold).length}} 部达标</small>
 </nav>
 <small v-if="day&&!history">同周相邻两天的周榜热度增量，仅列正增长。{{sourceTime?'数据截至 '+sourceTime:''}}</small>
 <div v-if="rows.length" class="posters">
  <article v-for="(r,i) in rows" :key="r.kind+r.title+i+r.poster">
   <img v-if="r.poster?.startsWith('https://')" :src="r.poster" alt="" loading="lazy" referrerpolicy="no-referrer" @error="$event.target.hidden=true">
   <div class="badges"><b v-if="!history">{{i+1}}</b><b :title="r.hot.toLocaleString()+' 热度'">🔥 {{(history?r.period==="日增":day)?"+":""}}{{heat(r.hot)}}</b></div>
   <div class="info">
    <strong>{{r.title}}</strong>
    <small>{{history?r.added:r.release||r.year}}</small>
    <small v-if="r.actors">{{r.actors}}</small>
    <span :class="{ok:['已添加','符合订阅','已入库','已订阅'].includes(r.status)}">{{r.status}}</span>
   </div>
  </article>
 </div>
 <p v-else-if="!busy&&board.configured&&board.enabled">{{history?'尚无自动订阅记录':day?'暂无可比较的增长数据，首日、跨周或缺少前一天快照时不排名。':'当前榜单暂无资源'}}</p>
</section>
</template>
<style scoped>
.heat{padding:clamp(10px,2vw,24px);font-size:14px;min-width:0}
header,nav,.badges{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header div{margin-right:auto}h2{font-size:21px;font-weight:650;margin:0}
small{display:block;opacity:.8;font-size:12px;line-height:1.7}
nav{margin:16px 0;padding:10px;border-radius:15px;background:#89829e12}
select{color:inherit;border:1px solid #8886;border-radius:12px;padding:6px 12px;background:transparent;appearance:auto}option{background:Canvas;color:CanvasText}button{font:inherit;border:0;color:inherit;cursor:pointer;padding:7px 14px;background:#9875f42b;border-radius:30px}
.active{background:linear-gradient(110deg,#7843e4,#9463ef);color:#fff}button:disabled{opacity:.5}
.posters{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,174px),1fr));gap:14px}
article{position:relative;isolation:isolate;aspect-ratio:2/3;overflow:hidden;border-radius:16px;background:linear-gradient(145deg,#504074,#14121c);color:white}
img,article:after{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:-2}
article:after{content:'';z-index:-1;background:linear-gradient(transparent 20%,#08071230 33%,#07060cf7)}
.badges{padding:9px;justify-content:space-between;gap:2px}
b,span{border-radius:16px;padding:4px 8px;font-size:12px;background:#080915b8;backdrop-filter:blur(10px)}
b:last-child{margin-left:auto}article:nth-child(-n+3) b:first-child{color:#ffe091}
.info{position:absolute;bottom:12px;left:10px;right:10px}
strong,article small{display:block;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
strong{font-size:16px}span{display:inline-block;margin-top:6px;background:#ffffff20}.ok{color:#94f5ca;background:#083c32cf}
p{padding:12px;background:#e6a23018;border-radius:10px}
@media(max-width:530px){.posters{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}button{font-size:12px;padding:7px 10px}.badges{padding:6px}b{font-size:11px;padding:4px 5px}strong{font-size:14px}}
</style>
