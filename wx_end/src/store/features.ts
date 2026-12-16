import { create } from 'zustand'
import { api } from '../services/api/client'

interface Features {
  ai_qa: boolean
  classroom_video: boolean
  classroom_article: boolean
  sms_login: boolean
  growth_alert_template_id: string
}

// 敏感/依赖第三方通道的能力默认关闭，只有后端明确开启才展示：
// - classroom_video: 审核期间通过 FEATURE_CLASSROOM_VIDEO=false 隐藏
// - sms_login: 后端配齐阿里云短信参数后自动返回 true，小程序自动亮起，无需重新发版审核
const defaultFeatures: Features = {
  ai_qa: false,
  classroom_video: false,
  classroom_article: true,
  sms_login: false,
  growth_alert_template_id: '',
}

export const useFeaturesStore = create<{
  features: Features
  loaded: boolean
  fetchFeatures: () => Promise<void>
}>((set) => ({
  features: defaultFeatures,
  loaded: false,
  fetchFeatures: async () => {
    try {
      const res = await api.get('/settings/features')
      const data = res.data
      if (data.status === 'success') {
        // 逐字段兜底：后端少回字段时不要顺手把敏感或未就绪能力打开
        set({
          features: {
            ai_qa: data.data?.ai_qa ?? defaultFeatures.ai_qa,
            classroom_video: data.data?.classroom_video ?? defaultFeatures.classroom_video,
            classroom_article: data.data?.classroom_article ?? defaultFeatures.classroom_article,
            sms_login: data.data?.sms_login ?? defaultFeatures.sms_login,
            growth_alert_template_id:
              typeof data.data?.growth_alert_template_id === 'string'
                ? data.data.growth_alert_template_id
                : defaultFeatures.growth_alert_template_id,
          },
          loaded: true,
        })
      } else {
        set({ loaded: true })
      }
    } catch {
      // 失败时保持保守默认值，只标记加载完成
      set({ loaded: true })
    }
  },
}))
