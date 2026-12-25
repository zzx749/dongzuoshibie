import { createRouter, createWebHistory } from 'vue-router'
import VideoManage from '../views/VideoManage.vue'
import CameraMonitor from '../views/CameraMonitor.vue'
import DetectVideo from '../views/DetectVideo.vue'
import DetectCamera from '../views/DetectCamera.vue'
import Persons from '../views/Persons.vue'
import CareOrders from '../views/CareOrders.vue'
import Binding from '../views/Binding.vue'
import InteractionView from '../views/InteractionView.vue'
import PoseView from '../views/PoseView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/videos' },
    { path: '/videos', name: 'videos', component: VideoManage },
    { path: '/detect', name: 'detect', component: DetectVideo },
    { path: '/cameras', name: 'cameras', component: CameraMonitor },
    { path: '/camera-detect', name: 'camera-detect', component: DetectCamera },
    { path: '/persons', name: 'persons', component: Persons },
    { path: '/orders', name: 'orders', component: CareOrders },
    { path: '/binding', name: 'binding', component: Binding },
    { path: '/interactions', name: 'interactions', component: InteractionView },
    { path: '/pose', name: 'pose', component: PoseView },
  ],
})
