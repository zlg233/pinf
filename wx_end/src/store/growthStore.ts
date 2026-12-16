import { create } from 'zustand';
import type {
  CreateGrowthInput,
  GrowthAssessment,
  GrowthRecord,
  UpdateGrowthInput,
} from '@/types/growth';
import * as growthApi from '@/services/api/growth';

interface GrowthState {
  records: Record<number, GrowthRecord[]>;
  assessments: Record<number, GrowthAssessment>;
  loading: boolean;
  assessmentLoading: boolean;
  narrativeLoading: boolean;
  error: string | null;
  assessmentError: string | null;

  fetch: (babyId: number) => Promise<void>;
  fetchAssessment: (
    babyId: number,
    options?: growthApi.GrowthAssessmentOptions,
  ) => Promise<GrowthAssessment | null>;
  add: (babyId: number, payloads: Array<CreateGrowthInput>) => Promise<void>;
  update: (recordId: number, payload: UpdateGrowthInput) => Promise<void>;
  remove: (recordId: number, babyId: number) => Promise<void>;
  clear: () => void;
}

export const useGrowthStore = create<GrowthState>((set, get) => ({
  records: {},
  assessments: {},
  loading: false,
  assessmentLoading: false,
  narrativeLoading: false,
  error: null,
  assessmentError: null,

  fetch: async (babyId: number) => {
    set({ loading: true, error: null });
    try {
      const list = await growthApi.listGrowth(babyId);
      const sorted = [...list].sort(
        (a, b) => new Date(a.recordedAt).getTime() - new Date(b.recordedAt).getTime()
      );
      set((state) => ({ records: { ...state.records, [babyId]: sorted }, loading: false }));
    } catch (error) {
      const message = error instanceof Error ? error.message : '获取成长记录失败';
      set({ error: message, loading: false });
      throw error;
    }
  },

  fetchAssessment: async (babyId: number, options = {}) => {
    const isNarrative = Boolean(options.withNarrative);
    set(
      isNarrative
        ? { narrativeLoading: true, assessmentError: null }
        : { assessmentLoading: true, assessmentError: null }
    );
    try {
      const result = await growthApi.fetchGrowthAssessment(babyId, {
        withNarrative: isNarrative,
        horizonWeeks: options.horizonWeeks ?? 4,
        useStoredContext: options.useStoredContext ?? true,
      });
      set((state) => ({
        assessments: { ...state.assessments, [babyId]: result },
        assessmentLoading: false,
        narrativeLoading: false,
        assessmentError: null,
      }));
      return result;
    } catch (error) {
      const message = error instanceof Error ? error.message : '获取生长评估失败';
      set({
        assessmentError: message,
        assessmentLoading: false,
        narrativeLoading: false,
      });
      return null;
    }
  },

  add: async (babyId: number, payloads: Array<CreateGrowthInput>) => {
    set({ loading: true, error: null });
    try {
      for (const payload of payloads) {
        await growthApi.createGrowth(babyId, payload);
      }
      await get().fetch(babyId);
      void get().fetchAssessment(babyId);
    } catch (error) {
      const message = error instanceof Error ? error.message : '新增成长记录失败';
      set({ error: message, loading: false });
      throw error;
    }
  },

  update: async (recordId: number, payload: UpdateGrowthInput) => {
    set({ loading: true, error: null });
    try {
      const updated = await growthApi.updateGrowth(recordId, payload);
      let targetBabyId: number | undefined;
      set((state) => {
        const babyEntry = Object.entries(state.records).find(([, list]) =>
          list.some((item) => item.id === recordId)
        );
        if (!babyEntry) {
          return { loading: false };
        }
        const [babyId, list] = babyEntry;
        targetBabyId = Number(babyId);
        const next = list.map((item) => (item.id === recordId ? updated : item));
        return { records: { ...state.records, [Number(babyId)]: next }, loading: false };
      });
      if (targetBabyId) {
        void get().fetchAssessment(targetBabyId);
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : '更新成长记录失败';
      set({ error: message, loading: false });
      throw error;
    }
  },

  remove: async (recordId: number, babyId: number) => {
    set({ loading: true, error: null });
    try {
      await growthApi.deleteGrowth(recordId);
      set((state) => {
        const list = state.records[babyId] || [];
        const next = list.filter((item) => item.id !== recordId);
        return { records: { ...state.records, [babyId]: next }, loading: false };
      });
      void get().fetchAssessment(babyId);
    } catch (error) {
      const message = error instanceof Error ? error.message : '删除成长记录失败';
      set({ error: message, loading: false });
      throw error;
    }
  },

  clear: () =>
    set({
      records: {},
      assessments: {},
      loading: false,
      assessmentLoading: false,
      narrativeLoading: false,
      error: null,
      assessmentError: null,
    }),
}));
