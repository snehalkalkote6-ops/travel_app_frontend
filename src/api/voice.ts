import { apiRequest } from './client';
import type { VoiceUploadResponse } from '@/types';

export function uploadVoiceAudio(formData: FormData): Promise<VoiceUploadResponse> {
  return apiRequest<VoiceUploadResponse>('/v1/voice/upload', {
    method: 'POST',
    body: formData,
    isFormData: true,
  });
}

