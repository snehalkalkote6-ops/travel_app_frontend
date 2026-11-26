/* eslint-disable */
/**
 * Generated from contracts/agents/auth.json via `npm run gen:types`. Do not edit manually.
 */

export interface AuthContract {
  otp_request?: {
    phone: string;
  };
  otp_request_response?: {
    request_sent: boolean;
    expires_in_sec: number;
    is_demo: boolean;
  };
  otp_verify?: {
    phone: string;
    otp: string;
  };
  otp_verify_response?: {
    access_token: string;
    refresh_token: string;
    token_type: "bearer";
    expires_in_sec: number;
  };
}
