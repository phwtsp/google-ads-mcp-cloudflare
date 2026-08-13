export type GoogleAdsRow = Record<string, unknown>;

export interface GoogleAdsSearchResponse {
  results?: GoogleAdsRow[];
  nextPageToken?: string;
  totalResultsCount?: string;
  fieldMask?: string;
  requestId?: string;
}

export interface GoogleTokenResponse {
  access_token?: string;
  expires_in?: number;
  token_type?: string;
  error?: string;
  error_description?: string;
}

export interface ReportResult {
  period: { label: string; startDate: string; endDate: string };
  rowCount: number;
  truncated: boolean;
  rows: GoogleAdsRow[];
}
