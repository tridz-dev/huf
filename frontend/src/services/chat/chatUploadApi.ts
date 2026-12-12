import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

/**
 * Transcribe audio only (no agent run). Returns transcript for streaming flow.
 */
export interface TranscribeAudioParams {
  filename: string;
  b64data: string;
  agent: string;
  conversation?: string;
  modelOverride?: string;
}

export interface TranscribeAudioResponse {
  success: boolean;
  conversation_id?: string;
  transcript?: string;
  message_id?: string;
  error?: string;
  file_url?: string;
}

export async function transcribeAudio(
  params: TranscribeAudioParams
): Promise<TranscribeAudioResponse> {
  try {
    const result = await call.post('huf.ai.agent.chat.upload_audio_and_transcribe_web', {
      filename: params.filename,
      b64data: params.b64data,
      agent: params.agent,
      conversation: params.conversation ?? undefined,
      transcribe_only: true,
      model_override: params.modelOverride ?? undefined,
    });
    return (result?.message ?? result) as TranscribeAudioResponse;
  } catch (error) {
    handleFrappeError(error, 'Error transcribing audio');
  }
}

export interface UploadFileParams {
  filename: string;
  b64data: string;
  agent: string;
  conversation?: string;
  modelOverride?: string;
}

export interface UploadFileResponse {
  success: boolean;
  conversation_id?: string;
  message_id?: string;
  text?: string;
  file_name?: string;
  error?: string;
}

export async function uploadFileAndProcess(
  params: UploadFileParams
): Promise<UploadFileResponse> {
  try {
    const result = await call.post('huf.ai.agent.chat.upload_file_and_process_web', {
      filename: params.filename,
      b64data: params.b64data,
      agent: params.agent,
      conversation: params.conversation ?? undefined,
      model_override: params.modelOverride ?? undefined,
    });
    return (result?.message ?? result) as UploadFileResponse;
  } catch (error) {
    handleFrappeError(error, 'Error uploading file');
    return { success: false, error: 'Error uploading file' };
  }
}

export interface UploadFileAttachmentParams {
  filename: string;
  b64data: string;
  agent: string;
  modelOverride?: string;
}

export interface UploadFileAttachmentResponse {
  success: boolean;
  file_id?: string;
  file_url?: string;
  filename?: string;
  error?: string;
}

export async function uploadFileAttachment(
  params: UploadFileAttachmentParams
): Promise<UploadFileAttachmentResponse> {
  try {
    const result = await call.post('huf.ai.agent.chat.upload_file_attachment_web', {
      filename: params.filename,
      b64data: params.b64data,
      agent: params.agent,
      model_override: params.modelOverride ?? undefined,
    });
    return (result?.message ?? result) as UploadFileAttachmentResponse;
  } catch (error) {
    handleFrappeError(error, 'Error uploading file');
    return { success: false, error: 'Error uploading file' };
  }
}

export interface PrepareMessageWithFileParams {
  file_id: string;
  filename: string;
  agent: string;
  conversation?: string;
  message?: string;
  modelOverride?: string;
  /** More staged images to attach to the same message. */
  extraFileIds?: string[];
}

export interface PrepareMessageWithFileFile {
  file_id: string;
  file_url: string;
  filename: string;
  is_image: number;
}

export interface PrepareMessageWithFileResponse {
  success: boolean;
  conversation_id?: string;
  message_id?: string;
  agent_prompt?: string;
  files?: PrepareMessageWithFileFile[];
  error?: string;
  is_audio?: boolean;
  transcript?: string;
  voice_message?: string;
  stt_model?: string;
}

export async function prepareMessageWithFile(
  params: PrepareMessageWithFileParams
): Promise<PrepareMessageWithFileResponse> {
  try {
    const result = await call.post('huf.ai.agent.chat.prepare_message_with_file_web', {
      file_id: params.file_id,
      filename: params.filename,
      agent: params.agent,
      conversation: params.conversation ?? undefined,
      message: params.message ?? '',
      model_override: params.modelOverride ?? undefined,
      extra_file_ids: params.extraFileIds?.length ? JSON.stringify(params.extraFileIds) : undefined,
    });
    return (result?.message ?? result) as PrepareMessageWithFileResponse;
  } catch (error) {
    handleFrappeError(error, 'Error preparing file attachment');
    return { success: false, error: 'Error preparing file attachment' };
  }
}
