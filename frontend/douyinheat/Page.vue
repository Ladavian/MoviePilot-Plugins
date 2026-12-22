<script setup>
import {ref,onMounted,computed} from 'vue'
const props=defineProps(['api','pluginId','sourcePluginId'])
const emit=defineEmits(['switch','close','action'])
const board=ref({rows:[]}),busy=ref(false),error=ref(''),kind=ref('movie')
const rows=computed(()=>board.value.rows.filter(r=>r.kind===kind.value))
async function load(preview=false){
 busy.value=true
 error.value=''
 try{
  const path='plugin/'+props.pluginId+'/'
  const res=preview?await props.api.post(path+'preview',{}):await props.api.get(path+'board')
  const data=res?.rows?res:res?.data
  if(!Array.isArray(data?.rows))throw Error()
  board.value=data
  if(!rows.value.length&&data.rows.length)kind.value=data.rows[0].kind
 }catch{error.value='读取失败，请稍后刷新或查看 MP 日志。'}
 finally{busy.value=false}
}
onMounted(()=>load())
</script>
<template>
<div class="heat">
 <header><div><strong>抖音影视榜</strong><small>{{board.time||'尚未刷新'}} {{board.time?(board.preview?' · 仅预览':' · 定时订阅'):''}}</small></div>
 <button @click="emit('switch')">设置</button><button class="primary" :disabled="busy" @click="load(true)">{{busy?'检查中…':'刷新预览'}}</button></header>
 <p v-if="error">{{error}}</p><p v-for="e in board.errors" :key="e">{{e}}</p>
 <nav><button v-for="(name,k) in {movie:'电影',tv:'电视剧'}" :key="k" :class="{chosen:k===kind}" @click="kind=k">{{name}}</button>
 <small v-if="rows.length">{{rows.filter(r=>r.hot>=r.threshold).length}} / {{rows.length}} 达标</small></nav>
 <small v-if="rows.length">榜单时间 {{rows[0].time||'未知'}} · 热度 ≥ {{rows[0].threshold.toLocaleString()}}</small>
 <p v-else>暂无榜单，请保存应用配置后刷新预览。</p>
 <article v-for="(r,i) in rows" :key="r.title+i">
  <b>{{String(i+1).padStart(2,'0')}}</b>
  <img v-if="r.poster.startsWith('https://')" :src="r.poster" alt="" loading="lazy" referrerpolicy="no-referrer" @error="$event.target.hidden=true">
  <div class="info"><strong>{{r.title}}</strong><small>{{r.year}} · {{r.hot.toLocaleString()}} 热度</small>
  <div class="track"><div :style="{width:100*r.hot/(rows[0].hot||1)+'%'}"></div></div></div>
  <span :class="{ok:['已添加','符合订阅'].includes(r.status)}">{{r.status}}</span>
 </article>
</div>
</template>
<style scoped>
.heat{padding:18px;font-size:14px}header,nav,article{display:flex;gap:10px;align-items:center}header,nav{flex-wrap:wrap}header strong{font-size:20px}header div,nav small{margin-right:auto}small{display:block;opacity:.7;margin:4px 0}button{padding:8px 12px;border-radius:10px;background:#8993a719}.primary{color:white;background:#6847cc}nav{margin:18px 0 12px}nav small{margin-left:auto;margin-right:0}.chosen,.ok{color:#119e86;background:#13bb9c19}article{padding:12px 0;border-bottom:1px solid #8993a72b}img{width:42px;height:60px;object-fit:cover;border-radius:7px}.info{flex:1;min-width:0;overflow-wrap:anywhere}b{font-variant-numeric:tabular-nums;opacity:.6}article:nth-of-type(-n+3) b{color:#ed7449;opacity:1}.track{background:#8993a722;height:4px;border-radius:3px}.track div{height:100%;background:linear-gradient(90deg,#805ce7,#ee8b69);border-radius:3px}span{font-size:12px;padding:5px;border-radius:7px}p{padding:12px;background:#e6a23018;border-radius:10px}
</style>
