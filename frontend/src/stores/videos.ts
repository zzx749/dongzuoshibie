import { defineStore } from 'pinia'
import { getVideos } from '../api'
import type { VideoSource } from '../types'

export const useVideoStore = defineStore('videos', {
  state: () => ({
    videos: [] as VideoSource[],
    loading: false,
  }),
  actions: {
    async fetchVideos() {
      this.loading = true
      try {
        this.videos = await getVideos()
      } finally {
        this.loading = false
      }
    },
    addVideo(v: VideoSource) {
      this.videos.unshift(v)
    },
    removeVideo(id: number) {
      this.videos = this.videos.filter((x) => x.id !== id)
    },
  },
})
