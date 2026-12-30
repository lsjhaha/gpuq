import { createRouter, createWebHashHistory } from 'vue-router'

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/analysis', component: () => import('@/views/Operations.vue') },
    { path: '/recovery', component: () => import('@/views/Operations.vue') },
    { path: '/flow', component: () => import('@/views/ScheduleFlow.vue') },
    { path: '/overview', redirect: '/' },
    { path: '/queue', redirect: '/jobs' },
    { path: '/experiments', component: () => import('@/views/Experiments.vue') },
    {
      path: '/',
      name: 'dashboard',
      component: () => import('@/views/Dashboard.vue'),
    },
    {
      path: '/servers',
      name: 'servers',
      component: () => import('@/views/Servers.vue'),
    },
    {
      path: '/jobs',
      name: 'jobs',
      component: () => import('@/views/Jobs.vue'),
    },
    {
      path: '/jobs/:id',
      name: 'job-detail',
      component: () => import('@/views/JobDetail.vue'),
    },
    {
      path: '/conda',
      name: 'conda',
      component: () => import('@/views/Conda.vue'),
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/views/Settings.vue'),
    },
  ],
})

export default router
