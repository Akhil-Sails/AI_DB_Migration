export type ErrorActionableFor = 'developer' | 'tech_lead' | 'system';

export interface ErrorResponse {
  id: string;
  code: string;
  message: string;
  tableName?: string;
  stage?: string;
  actionableFor?: ErrorActionableFor;
  retryable?: boolean;
  blocking?: boolean;
  technicalDetails?: string;
  timestamp: string;
}
