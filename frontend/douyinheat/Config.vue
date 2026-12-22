<script setup>
import {ref,computed} from 'vue'
const props=defineProps(['initialConfig','api','pluginId','sourcePluginId'])
const emit=defineEmits(['save','close','switch'])
const c=ref({enabled:false,daily:true,use_day:false,auto:false,movie:true,tv:true,movie_min:1000000,tv_min:1000000,hour:1,limit:3,...props.initialConfig})
const valid=computed(()=>{
 const v=c.value
 return (v.movie||v.tv)&&
 ['movie_min','tv_min','hour','limit'].every(k=>Number.isSafeInteger(v[k]))&&
 v.movie_min>0&&v.tv_min>0&&v.hour>=0&&v.hour<=23&&v.limit>=1&&v.limit<=40
})
</script>
<template>
<form class="settings" @submit.prevent="valid && emit('save',{...c})">
 <header><strong>抖音影视榜</strong><label><input type="checkbox" role="switch" v-model="c.enabled"> 启用插件</label></header>
 <small>使用抖音公开热搜和豆瓣片名匹配，无需密钥。每小时采集，按话题峰值排名，100 万填 1000000。</small>
 <section>
  <div v-for="(name,k) in {movie:'电影',tv:'电视剧'}" :key="k">
   <label><input type="checkbox" v-model="c[k]"> {{name}}最低热度</label>
   <input type="number" v-model.number="c[k+'_min']" :disabled="!c[k]" min="1" :aria-label="name+'最低热度'">
  </div>
  <label>订阅依据<select v-model="c.use_day"><option :value="false">周榜 · 本周峰值</option><option :value="true">日榜 · 当日峰值</option></select></label>
  <label>每日订阅检查<select v-model="c.hour"><option v-for="n in 24" :key="n" :value="n-1">{{String(n-1).padStart(2,'0')}}:05</option></select></label>
  <label>单次新增上限<input type="number" min="1" max="40" v-model.number="c.limit"></label>
 </section>
 <header><label><input type="checkbox" role="switch" v-model="c.daily" :disabled="!c.enabled"> 每小时采集</label>
 <label><input type="checkbox" role="switch" v-model="c.auto" :disabled="!c.enabled || !c.daily"> 自动添加订阅</label></header>
 <small>{{!valid?'请核对榜单和数值范围':c.enabled&&c.daily&&c.auto?'定时执行时先检查电影，再检查电视剧。已有订阅和已入库内容将跳过。':'保存后可在数据页预览，不会新增订阅。'}}</small>
 <footer><button type="button" @click="emit('close')">取消</button><button :disabled="!valid">保存设置</button></footer>
</form>
</template>
<style scoped>
.settings{display:grid;gap:16px;padding:18px;font-size:14px}header,footer{display:flex;align-items:center;justify-content:space-between}strong{font-size:19px}small{opacity:.75;line-height:1.7}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr));gap:18px}input:not([type=checkbox]),select{display:block;width:100%;margin-top:7px;border:1px solid #8993a755;border-radius:10px;padding:10px;color:inherit;background:#8993a710}option{color:CanvasText;background:Canvas}label{cursor:pointer}input[type=checkbox]{appearance:none;display:inline-block;width:38px;height:22px;vertical-align:middle;background:#84879b75;border-radius:20px;padding:3px;cursor:pointer}input[type=checkbox]:checked{background:#8756ee}input[type=checkbox]::after{content:'';display:block;background:white;width:16px;height:16px;border-radius:50%;transition:transform .15s}input[type=checkbox]:checked::after{transform:translateX(16px)}button{padding:9px 18px;border-radius:10px}button:last-child{background:#6847cc;color:white}:disabled{opacity:.5}
</style>
