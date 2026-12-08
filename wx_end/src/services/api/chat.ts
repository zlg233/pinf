import { api } from './client';
import type { ChatMessage, ChatPagination, ChatSource, SendChatPayload } from '@/types/chat';

interface ApiResponse<T> { status: string; message?: string; data: T; }
interface ChatSendData { userMessage: ChatMessage; aiMessage: ChatMessage; sources?: ChatSource[]; }
interface ChatHistoryApiResponse extends ApiResponse<ChatMessage[]> { pagination: ChatPagination; }
export interface ChatHistoryParams { page?: number; per_page?: number; babyId?: number; }

export const sendChatMessage = async (payload: SendChatPayload): Promise<ChatSendData> => {
  // RAG 检索 + 宝宝健康画像 + 大模型生成通常耗时 15-40 秒，配置长超时并关闭自动重试避免重复提问
  const res = await api.post<ApiResponse<ChatSendData>>('/chat/send', payload, {
    timeout: 90000,
    retries: 0,
  });
  return res.data.data;
};
export const getChatHistory = async (params?: ChatHistoryParams): Promise<{ messages: ChatMessage[]; pagination: ChatPagination }> => { const res = await api.get<ChatHistoryApiResponse>('/chat/history', params); return { messages: res.data.data, pagination: res.data.pagination }; };
export const clearChatHistory = async (params?: Pick<ChatHistoryParams, 'babyId'>): Promise<void> => { await api.delete('/chat/history', params); };
