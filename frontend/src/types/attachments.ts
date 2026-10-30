// Privacy Phase 2 — Attachments (mirror backend/app/schemas/attachments.py)

export interface Attachment {
  id: string;
  file_name: string;
  content_type: string;
  file_size: number;
  sha256: string | null;
  reference_doctype: string | null;
  reference_id: string | null;
  category: string | null;
  description: string | null;
  creation: string;
}

export interface AttachmentDownloadResponse {
  url: string;
  expires_in: number;
}

export interface AttachmentExportItem {
  id: string;
  file_name: string;
  url: string;
}

export interface AttachmentExportResponse {
  items: AttachmentExportItem[];
  expires_in: number;
}
