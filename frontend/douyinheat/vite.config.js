import {defineConfig} from 'vite'
import vue from '@vitejs/plugin-vue'
import {federation} from '@module-federation/vite'

export default defineConfig({
  base:'./',
  plugins:[vue(),federation({
    name:'DouyinHeat',filename:'assets/remoteEntry.js',dts:false,
    exposes:{'./AppPage':'./AppPage.vue','./Page':'./Page.vue','./Config':'./Config.vue'},
    shared:{vue:{requiredVersion:false,import:false,singleton:true}}
  })],
  build:{target:'esnext',outDir:'../../plugins.v3/douyinheat/dist',emptyOutDir:true,cssCodeSplit:true}
})
