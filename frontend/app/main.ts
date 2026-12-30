import { createApp } from 'vue'
import './app.css'
import App from './App.vue'
import { locale, setLocale } from './i18n'

setLocale(locale.value)
createApp(App).mount('#app')
