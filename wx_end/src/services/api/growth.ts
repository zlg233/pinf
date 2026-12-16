import { api } from './client';
import type {
  CreateGrowthInput,
  DevelopmentAssessment,
  DevelopmentAssessmentInput,
  FeedingLog,
  FeedingLogInput,
  GrowthAlertSummary,
  GrowthAssessment,
  GrowthRecord,
  UpdateGrowthInput,
} from '@/types/growth';

interface ApiResponse<T> { status: string; message?: string; data: T; }

export interface GrowthAssessmentOptions {
  /** 是否让后端生成家长可读解读（需服务端配置模型密钥，未配置时自动降级为模板文案）。 */
  withNarrative?: boolean;
  /** 趋势预测周数，默认 4 周。 */
  horizonWeeks?: number;
  /** 默认 true：从服务端读取喂养日记与发育评估，不再要求调用方手工传。 */
  useStoredContext?: boolean;
}

export const listGrowth = async (babyId: number): Promise<GrowthRecord[]> => { const res = await api.get<ApiResponse<GrowthRecord[]>>(`/babies/${babyId}/growth`); return res.data.data; };
export const createGrowth = async (babyId: number, payload: CreateGrowthInput): Promise<GrowthRecord> => { const res = await api.post<ApiResponse<GrowthRecord>>(`/babies/${babyId}/growth`, payload); return res.data.data; };
export const updateGrowth = async (id: number, payload: UpdateGrowthInput): Promise<GrowthRecord> => { const res = await api.put<ApiResponse<GrowthRecord>>(`/growth/${id}`, payload); return res.data.data; };
export const deleteGrowth = async (id: number): Promise<void> => { await api.delete(`/growth/${id}`); };

/**
 * 完整评估：数据清洗 + Z 分数 + 黄橙红三级预警 + 趋势预测 + 综合风险 + 可选解读。
 * 计算是幂等的，用 GET 并靠查询参数传选项。
 */
export const fetchGrowthAssessment = async (
  babyId: number,
  options: GrowthAssessmentOptions = {},
): Promise<GrowthAssessment> => {
  const res = await api.get<ApiResponse<GrowthAssessment>>(`/babies/${babyId}/growth/assessment`, {
    withNarrative: options.withNarrative ? 1 : 0,
    horizonWeeks: options.horizonWeeks ?? 4,
    useStoredContext: options.useStoredContext === false ? 0 : 1,
  });
  return res.data.data;
};

/** 轻量查询：列表页与预警色卡只需要等级、原因与建议动作。 */
export const fetchGrowthAlert = async (babyId: number): Promise<GrowthAlertSummary> => {
  const res = await api.get<ApiResponse<GrowthAlertSummary>>(`/babies/${babyId}/growth/alert`);
  return res.data.data;
};

/** 录入或覆盖当日喂养日记。 */
export const upsertFeedingLog = async (
  babyId: number,
  payload: FeedingLogInput,
): Promise<FeedingLog> => {
  const res = await api.post<ApiResponse<FeedingLog>>(`/babies/${babyId}/feeding`, payload);
  return res.data.data;
};

export const listFeedingLogs = async (
  babyId: number,
  days: number = 30,
): Promise<FeedingLog[]> => {
  const res = await api.get<ApiResponse<FeedingLog[]>>(`/babies/${babyId}/feeding`, { days });
  return res.data.data;
};

/** 新增发育评估记录。 */
export const createDevelopmentAssessment = async (
  babyId: number,
  payload: DevelopmentAssessmentInput,
): Promise<DevelopmentAssessment> => {
  const res = await api.post<ApiResponse<DevelopmentAssessment>>(`/babies/${babyId}/development`, payload);
  return res.data.data;
};

export const listDevelopmentAssessments = async (
  babyId: number,
): Promise<DevelopmentAssessment[]> => {
  const res = await api.get<ApiResponse<DevelopmentAssessment[]>>(`/babies/${babyId}/development`);
  return res.data.data;
};
