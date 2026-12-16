/**
 * 成长记录 API
 */
import { api } from './client';
import type {
  CreateGrowthInput,
  GrowthAlertSummary,
  GrowthAssessment,
  GrowthRecord,
  UpdateGrowthInput,
} from '@/types/growth';

export interface GrowthAssessmentOptions {
  withNarrative?: boolean;
  horizonWeeks?: number;
  useStoredContext?: boolean;
}

interface ApiResponse<T> {
  status: string;
  message?: string;
  data: T;
}

export const listGrowth = async (babyId: number): Promise<GrowthRecord[]> => {
  const res = await api.get<ApiResponse<GrowthRecord[]>>(`/babies/${babyId}/growth`);
  return res.data.data;
};

export const createGrowth = async (
  babyId: number,
  payload: CreateGrowthInput
): Promise<GrowthRecord> => {
  const res = await api.post<ApiResponse<GrowthRecord>>(`/babies/${babyId}/growth`, payload);
  return res.data.data;
};

export const updateGrowth = async (
  id: number,
  payload: UpdateGrowthInput
): Promise<GrowthRecord> => {
  const res = await api.put<ApiResponse<GrowthRecord>>(`/growth/${id}`, payload);
  return res.data.data;
};

export const deleteGrowth = async (id: number): Promise<void> => {
  await api.delete(`/growth/${id}`);
};

export const fetchGrowthAssessment = async (
  babyId: number,
  options: GrowthAssessmentOptions = {}
): Promise<GrowthAssessment> => {
  const res = await api.get<ApiResponse<GrowthAssessment>>(
    `/babies/${babyId}/growth/assessment`,
    {
      params: {
        withNarrative: options.withNarrative ? 1 : 0,
        horizonWeeks: options.horizonWeeks ?? 4,
        useStoredContext: options.useStoredContext === false ? 0 : 1,
      },
    }
  );
  return res.data.data;
};

export const fetchGrowthAlert = async (babyId: number): Promise<GrowthAlertSummary> => {
  const res = await api.get<ApiResponse<GrowthAlertSummary>>(`/babies/${babyId}/growth/alert`);
  return res.data.data;
};
