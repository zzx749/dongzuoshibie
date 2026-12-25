<script setup lang="ts">
import { useRoute } from 'vue-router'
import { Aim, Connection, Odometer, Tickets, User, VideoCamera, VideoPlay, View, MagicStick } from '@element-plus/icons-vue'

const route = useRoute()
</script>

<template>
  <el-container class="app-container">
    <el-header class="app-header">
      <div class="app-title">基于人体目标检测的照护动作识别系统 V1.0</div>
      <div class="app-sub">第一阶段 · 视频管理与摄像头监测</div>
    </el-header>
    <el-container>
      <el-aside width="200px">
        <el-menu :default-active="route.path" router class="app-menu">
          <el-menu-item index="/videos">
            <el-icon><VideoPlay /></el-icon>
            <span>视频管理</span>
          </el-menu-item>
          <el-menu-item index="/detect">
            <el-icon><Aim /></el-icon>
            <span>视频检测</span>
          </el-menu-item>
          <el-menu-item index="/cameras">
            <el-icon><VideoCamera /></el-icon>
            <span>摄像头监测</span>
          </el-menu-item>
          <el-menu-item index="/camera-detect">
            <el-icon><View /></el-icon>
            <span>摄像头检测</span>
          </el-menu-item>
          <el-menu-item index="/persons">
            <el-icon><User /></el-icon>
            <span>人员档案</span>
          </el-menu-item>
          <el-menu-item index="/orders">
            <el-icon><Tickets /></el-icon>
            <span>照护工单</span>
          </el-menu-item>
          <el-menu-item index="/binding">
            <el-icon><Connection /></el-icon>
            <span>身份绑定</span>
          </el-menu-item>
          <el-menu-item index="/interactions">
            <el-icon><Odometer /></el-icon>
            <span>交互状态分析</span>
          </el-menu-item>
          <el-menu-item index="/pose">
            <el-icon><MagicStick /></el-icon>
            <span>姿态与动作分析</span>
          </el-menu-item>
        </el-menu>
      </el-aside>
      <el-main class="app-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style>
.app-container {
  height: 100vh;
}
.app-header {
  display: flex;
  flex-direction: column;
  justify-content: center;
  border-bottom: 1px solid #e4e7ed;
  background: #fff;
}
.app-title {
  font-size: 18px;
  font-weight: 600;
  color: #303133;
}
.app-sub {
  font-size: 12px;
  color: #909399;
  margin-top: 2px;
}
.app-menu {
  border-right: none;
  height: 100%;
}
.app-main {
  background: #f5f7fa;
}
</style>
