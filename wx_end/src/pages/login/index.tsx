import React, { useState, useRef, useEffect, useCallback } from 'react';
import { View, Text } from '@tarojs/components';
import Taro from '@tarojs/taro';
import { useAuthStore } from '@/store';
import { useFeaturesStore } from '@/store/features';
import { sendPhoneCode, phoneLogin, passwordLogin, wxMiniprogramLogin, wxBindPhone } from '@/services/api/auth';
import { Button } from '@tarojs/components';
import { OrganicBackground } from '@/components/ui/OrganicBackground';
import { OrganicCard } from '@/components/ui/OrganicCard';
import { OrganicButton } from '@/components/ui/OrganicButton';
import { Input } from '@/components/ui/Input';
import { notify } from '@/utils/feedback';
import { CONSENT_REQUIRED_MESSAGE, ensureConsent } from '@/domain/legal/consent';
import { resolveLoginModeState, type LoginMode } from '@/domain/auth/loginModes';
import './index.scss';

export default function LoginPage() {
  // ---- Form State ----
  const [loginMode, setLoginMode] = useState<LoginMode>('code');
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [isSendingCode, setIsSendingCode] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [debugCode, setDebugCode] = useState('');
  const [formError, setFormError] = useState('');
  const [isWechatLoading, setIsWechatLoading] = useState(false);
  const [agreedToTerms, setAgreedToTerms] = useState(false);

  const countdownRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const authStore = useAuthStore();
  const { features, loaded: featuresLoaded, fetchFeatures } = useFeaturesStore();
  const { showCodeMode, effectiveMode } = resolveLoginModeState(features.sms_login, loginMode);

  useEffect(() => {
    if (!featuresLoaded) {
      fetchFeatures();
    }
  }, [featuresLoaded, fetchFeatures]);

  // ---- Cleanup on Unmount ----
  useEffect(() => {
    return () => {
      if (countdownRef.current) {
        clearInterval(countdownRef.current);
      }
    };
  }, []);

  // ---- Countdown Timer ----
  const startCountdown = useCallback((seconds = 60) => {
    setCountdown(seconds);
    if (countdownRef.current) clearInterval(countdownRef.current);
    countdownRef.current = setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          if (countdownRef.current) clearInterval(countdownRef.current);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
  }, []);

  // ---- Validation Helpers ----
  const validatePhone = (p: string): boolean => /^1[3-9]\d{9}$/.test(p);
  const validatePassword = (p: string): boolean =>
    /^(?=.*[A-Za-z])(?=.*\d)[A-Za-z\d]{8,16}$/.test(p);

  // ---- Send Verification Code ----
  const handleSendCode = async () => {
    // 未同意协议前不发起验证码请求
    const consentError = ensureConsent(agreedToTerms);
    if (consentError) {
      setFormError(consentError);
      return;
    }
    if (!phone) {
      setFormError('请输入手机号');
      return;
    }
    if (!validatePhone(phone)) {
      setFormError('手机号格式不正确');
      return;
    }

    setFormError('');
    setIsSendingCode(true);
    try {
      const res = await sendPhoneCode(phone);
      const code = res?.data?.code;
      if (code) {
        setDebugCode(code);
      }
      startCountdown();
      notify('验证码已发送');
    } catch (err: any) {
      const msg = err?.response?.data?.message || '发送验证码失败';
      setFormError(msg);
      notify(msg);
    } finally {
      setIsSendingCode(false);
    }
  };

  // ---- Login ----
  const handleLogin = async () => {
    // Check terms agreement
    const consentError = ensureConsent(agreedToTerms);
    if (consentError) {
      setFormError(consentError);
      return;
    }

    // Phone validation
    if (!phone) {
      setFormError('请输入手机号');
      return;
    }
    if (!validatePhone(phone)) {
      setFormError('手机号格式不正确');
      return;
    }

    // Code / Password validation
    if (effectiveMode === 'code') {
      if (!code) {
        setFormError('请输入验证码');
        return;
      }
      if (code.length !== 6) {
        setFormError('验证码为6位数字');
        return;
      }
    } else {
      if (!password) {
        setFormError('请输入密码');
        return;
      }
      if (!validatePassword(password)) {
        setFormError('密码需8-16位，包含字母和数字');
        return;
      }
    }

    setFormError('');
    setIsLoading(true);
    try {
      const res =
        effectiveMode === 'code'
          ? await phoneLogin(phone, code)
          : await passwordLogin(phone, password);

      const { token, user, need_set_password } = res.data;

      await authStore.login(user, token, need_set_password);

      if (need_set_password) {
        await Taro.redirectTo({ url: '/pages/set-password/index' });
      } else {
        await Taro.switchTab({ url: '/pages/index/index' });
      }
    } catch (err: any) {
      const msg = err?.response?.data?.message || '登录失败，请重试';
      setFormError(msg);
      notify(msg);
    } finally {
      setIsLoading(false);
    }
  };

  // ---- WeChat Mini Program Login ----
  const handleWechatLogin = async (e: any) => {
    // Check terms agreement
    const consentError = ensureConsent(agreedToTerms);
    if (consentError) {
      setFormError(consentError);
      return;
    }

    setFormError('');
    setIsWechatLoading(true);
    try {
      const res = await wxMiniprogramLogin();
      const { token, user, is_new_user } = res.data;

      await authStore.login(user, token, is_new_user);

      if (is_new_user) {
        // 新用户通过 getPhoneNumber 获取手机号（后端按 JWT 绑定到当前用户）
        const mpCode = e?.detail?.code;
        if (mpCode) {
          await wxBindPhone(mpCode);
        }
        await Taro.redirectTo({ url: '/pages/set-password/index' });
      } else {
        await Taro.switchTab({ url: '/pages/index/index' });
      }
    } catch (err: any) {
      const msg = err?.response?.data?.message || err?.message || '微信登录失败';
      setFormError(msg);
      notify(msg);
    } finally {
      setIsWechatLoading(false);
    }
  };

  // ---- Event Handlers ----
  const handleModeChange = (mode: LoginMode) => {
    setLoginMode(mode);
    setFormError('');
  };

  const handlePhoneInput = (e: any) => {
    setPhone(e.detail.value);
    setFormError('');
  };

  const handleCodeInput = (e: any) => {
    setCode(e.detail.value);
    setFormError('');
  };

  const handlePasswordInput = (e: any) => {
    setPassword(e.detail.value);
    setFormError('');
  };

  // 未勾选同意时不渲染 getPhoneNumber 按钮，避免拉起微信手机号授权组件
  const handleWechatWithoutConsent = () => {
    setFormError(CONSENT_REQUIRED_MESSAGE);
  };

  const isSendCodeDisabled = countdown > 0 || isSendingCode;

  // ---- Render ----
  return (
    <OrganicBackground variant="morning">
      <View className="login">
        <View className="login__scroll-content">
          {/* ---- Logo Area ---- */}
          <View className="login__logo-area">
            <Text className="login__app-name">萌芽护航</Text>
            <Text className="login__slogan">新生儿/早产儿健康管理</Text>
          </View>

          {/* ---- Login Card ---- */}
          <OrganicCard>
            <View className="login__card-content">
              <Text className="login__card-title">手机号登录</Text>

              {/* ---- Mode Switch（后端开通阿里云短信后自动亮出验证码登录，免审核） ---- */}
              {showCodeMode && (
                <View className="login__mode-switch">
                  <View
                    className={`login__mode-btn${effectiveMode === 'code' ? ' login__mode-btn--active' : ''}`}
                    hoverClass="login__mode-btn--hover"
                    onClick={() => handleModeChange('code')}
                  >
                    <Text
                      className={`login__mode-text${effectiveMode === 'code' ? ' login__mode-text--active' : ''}`}
                    >
                      验证码登录
                    </Text>
                  </View>
                  <View
                    className={`login__mode-btn${effectiveMode === 'password' ? ' login__mode-btn--active' : ''}`}
                    hoverClass="login__mode-btn--hover"
                    onClick={() => handleModeChange('password')}
                  >
                    <Text
                      className={`login__mode-text${effectiveMode === 'password' ? ' login__mode-text--active' : ''}`}
                    >
                      密码登录
                    </Text>
                  </View>
                </View>
              )}

              {/* ---- Phone Input ---- */}
              <View className="login__field">
                <Input
                  type="text"
                  maxlength={11}
                  placeholder="请输入手机号"
                  value={phone}
                  onInput={handlePhoneInput}
                />
              </View>

              {/* ---- Code Mode ---- */}
              {effectiveMode === 'code' && (
                <View className="login__field">
                  <View className="login__code-row">
                    <View className="login__code-input-wrap">
                      <Input
                        type="number"
                        maxlength={6}
                        placeholder="请输入验证码"
                        value={code}
                        onInput={handleCodeInput}
                        containerStyle={{ marginBottom: 0 }}
                      />
                    </View>
                    <View
                      className={`login__send-code-btn${isSendCodeDisabled ? ' login__send-code-btn--disabled' : ''}`}
                      hoverClass="login__send-code-btn--hover"
                      onClick={isSendCodeDisabled ? undefined : handleSendCode}
                    >
                      <Text className="login__send-code-text">
                        {isSendingCode
                          ? '发送中...'
                          : countdown > 0
                            ? `${countdown}s`
                            : '获取验证码'}
                      </Text>
                    </View>
                  </View>
                </View>
              )}

              {/* ---- Password Mode ---- */}
              {effectiveMode === 'password' && (
                <View className="login__field">
                  <Input
                    type="text"
                    password
                    maxlength={16}
                    placeholder="请输入密码（8-16位字母+数字）"
                    value={password}
                    onInput={handlePasswordInput}
                  />
                </View>
              )}

              {/* ---- Debug Code Display ---- */}
              {debugCode && (
                <View className="login__debug-code">
                  <Text className="login__debug-code-text">
                    调试验证码: {debugCode}
                  </Text>
                </View>
              )}

              {/* ---- Error Text ---- */}
              {formError && (
                <View className="login__error">
                  <Text className="login__error-text">{formError}</Text>
                </View>
              )}

              {/* ---- WeChat Login Button ---- */}
              <View className="login__wechat-section">
                <View className="login__divider">
                  <View className="login__divider-line" />
                  <Text className="login__divider-text">微信授权</Text>
                  <View className="login__divider-line" />
                </View>
                {agreedToTerms ? (
                  <Button
                    className="login__wechat-btn"
                    openType="getPhoneNumber"
                    onGetPhoneNumber={handleWechatLogin}
                    loading={isWechatLoading}
                    disabled={isWechatLoading || isLoading}
                  >
                    微信一键登录
                  </Button>
                ) : (
                  <Button
                    className="login__wechat-btn"
                    onClick={handleWechatWithoutConsent}
                    disabled={isLoading}
                  >
                    微信一键登录
                  </Button>
                )}
              </View>

              {/* ---- Terms Agreement ---- */}
              <View className="login__terms">
                <View
                  className={`login__checkbox${agreedToTerms ? ' login__checkbox--checked' : ''}`}
                  onClick={() => setAgreedToTerms(!agreedToTerms)}
                >
                  {agreedToTerms && <Text className="login__checkbox-icon">✓</Text>}
                </View>
                <Text className="login__terms-text">
                  我已阅读并同意
                  <Text className="login__terms-link" onClick={() => Taro.navigateTo({ url: '/pages/terms/index' })}>《用户服务协议》</Text>
                  和
                  <Text className="login__terms-link" onClick={() => Taro.navigateTo({ url: '/pages/privacy/index' })}>《隐私政策》</Text>
                </Text>
              </View>

              {/* ---- Login Button ---- */}
              <View className="login__submit-btn">
                <OrganicButton
                  title="登录"
                  variant="primary"
                  size="large"
                  loading={isLoading}
                  disabled={isLoading || !agreedToTerms}
                  onPress={handleLogin}
                />
              </View>
            </View>
          </OrganicCard>
        </View>
      </View>
    </OrganicBackground>
  );
}
