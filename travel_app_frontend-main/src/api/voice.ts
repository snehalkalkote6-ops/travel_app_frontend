import { env } from '@/config/env';
import { adaptVoiceUploadResponse } from './adapter';
import { apiRequest } from './client';
import type { VoiceUploadResponse } from '@/types';

export async function uploadVoiceAudio(
  formData: FormData
): Promise<VoiceUploadResponse> {
  const raw = await apiRequest<any>('/v1/voice/upload', {
    method: 'POST',
    body: formData,
    isFormData: true,
  });
  return env.USE_MOCK
    ? (raw as VoiceUploadResponse)
    : adaptVoiceUploadResponse(raw);
}

