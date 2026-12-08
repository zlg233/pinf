import { api } from './client';
import type {
  BabyCareProfile,
  CarePlanAgeMetrics,
  CarePlanCheckinInput,
  CarePlanRecord,
  CareTaskLogRecord,
  CareTaskProgress,
  CurrentCarePlanData,
  UpsertBabyCareProfileInput,
} from '@/types/carePlan';

interface ApiResponse<T> {
  status: string;
  message?: string;
  data: T;
}

export const getBabyCareProfile = async (
  babyId: number
): Promise<{ hasProfile: boolean; profile: BabyCareProfile | null; age: CarePlanAgeMetrics }> => {
  const res = await api.get<
    ApiResponse<{ hasProfile: boolean; profile: BabyCareProfile | null; age: CarePlanAgeMetrics }>
  >(`/babies/${babyId}/care-profile`);
  return res.data.data;
};

export const saveBabyCareProfile = async (
  babyId: number,
  payload: UpsertBabyCareProfileInput
): Promise<{ hasProfile: boolean; profile: BabyCareProfile; age: CarePlanAgeMetrics }> => {
  const res = await api.put<
    ApiResponse<{ hasProfile: boolean; profile: BabyCareProfile; age: CarePlanAgeMetrics }>
  >(`/babies/${babyId}/care-profile`, payload);
  return res.data.data;
};

export const getCurrentBabyCarePlan = async (
  babyId: number,
  params?: { auto?: 1; date?: string }
): Promise<CurrentCarePlanData> => {
  const res = await api.get<ApiResponse<CurrentCarePlanData>>(
    `/babies/${babyId}/care-plans/current`,
    params
  );
  return res.data.data;
};

export const generateBabyCarePlan = async (
  babyId: number,
  payload?: { checkin?: CarePlanCheckinInput; referenceDate?: string }
): Promise<{ plan: CarePlanRecord; taskProgress: CareTaskProgress }> => {
  const res = await api.post<ApiResponse<{ plan: CarePlanRecord; taskProgress: CareTaskProgress }>>(
    `/babies/${babyId}/care-plans/generate`,
    payload || {},
    { timeout: 60000, retries: 0 }
  );
  return res.data.data;
};

export const toggleCarePlanTask = async (
  planId: number,
  payload: { taskCode: string; completed: boolean; recordValue?: string; date?: string }
): Promise<{ log: CareTaskLogRecord; taskProgress: CareTaskProgress }> => {
  const res = await api.post<
    ApiResponse<{ log: CareTaskLogRecord; taskProgress: CareTaskProgress }>
  >(`/care-plans/${planId}/tasks/toggle`, payload);
  return res.data.data;
};
