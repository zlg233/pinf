import { describe, expect, test } from 'bun:test';
import { cleanArticleHtml } from '../src/utils/articleHtml';
import { resolveLoginModeState, canManagePassword } from '../src/domain/auth/loginModes';

describe('cleanArticleHtml 安全清洗', () => {
  test('将 data-src 转为 src 并自适应图片宽度', () => {
    const html = '<p>内容</p><img data-src="https://mmbiz.qpic.cn/demo.jpg" width="1080" />';
    const cleaned = cleanArticleHtml(html);
    expect(cleaned).toContain('src="https://mmbiz.qpic.cn/demo.jpg"');
    expect(cleaned).toContain('width:100%');
    expect(cleaned).not.toContain('width="1080"');
  });

  test('不反转义 &lt; / &gt;，避免服务端转义文本被重新构造成 HTML 标签', () => {
    const escaped = '<p>示例：&lt;script&gt;alert(1)&lt;/script&gt; 与 &lt;img src=x onerror=alert(1)&gt;</p>';
    const cleaned = cleanArticleHtml(escaped);
    expect(cleaned).not.toContain('<script>');
    expect(cleaned).not.toContain('<img src=x');
    expect(cleaned).toContain('&lt;script&gt;');
  });

  test('丢弃非 http(s) 图片协议（如 javascript:）', () => {
    const html = '<img src="javascript:alert(1)" />';
    const cleaned = cleanArticleHtml(html);
    expect(cleaned).not.toContain('javascript:');
  });
});

describe('resolveLoginModeState 阿里云短信热上线开关', () => {
  test('sms_login=false 时自动隐藏验证码模式并切回密码模式', () => {
    const state = resolveLoginModeState(false, 'code');
    expect(state.showCodeMode).toBe(false);
    expect(state.effectiveMode).toBe('password');
  });

  test('sms_login=true 时允许使用验证码模式', () => {
    const state = resolveLoginModeState(true, 'code');
    expect(state.showCodeMode).toBe(true);
    expect(state.effectiveMode).toBe('code');
  });
});

describe('canManagePassword 纯微信账号密码菜单控制', () => {
  test('仅绑定手机号的用户允许管理密码，纯微信无手机号账号不显示修改密码', () => {
    expect(canManagePassword(null)).toBe(false);
    expect(canManagePassword({ phone: '' })).toBe(false);
    expect(canManagePassword({ phone: '   ' })).toBe(false);
    expect(canManagePassword({ phone: '13200000000' })).toBe(true);
  });
});
