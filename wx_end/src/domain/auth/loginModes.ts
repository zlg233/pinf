export type LoginMode = 'code' | 'password';

export interface LoginModeState {
  showCodeMode: boolean;
  effectiveMode: LoginMode;
}

/**
 * 根据后端 /api/settings/features 下发的 sms_login 决定登录页模式：
 * - 未开通短信服务（sms_login=false）：隐藏验证码登录，默认切到密码登录
 * - 后端配置阿里云短信后（sms_login=true）：自动开放验证码登录，无需小程序重新构建审核
 */
export const resolveLoginModeState = (
  smsLoginEnabled: boolean,
  selectedMode: LoginMode
): LoginModeState => {
  if (!smsLoginEnabled) {
    return {
      showCodeMode: false,
      effectiveMode: 'password',
    };
  }
  return {
    showCodeMode: true,
    effectiveMode: selectedMode,
  };
};
