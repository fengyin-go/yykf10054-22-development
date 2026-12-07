import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import LubricationCenter from '@/views/LubricationCenter.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/lubrication-center', name: 'lubrication-center', component: LubricationCenter },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
