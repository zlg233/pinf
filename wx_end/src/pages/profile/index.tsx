import React, { useState, useMemo } from 'react';
import { View, Text } from '@tarojs/components';
import Taro from '@tarojs/taro';
import { useAuthStore } from '@/store';
import { updateProfile } from '@/services/api/auth';
import { OrganicBackground } from '@/components/ui/OrganicBackground';
import { OrganicCard } from '@/components/ui/OrganicCard';
import { OrganicButton } from '@/components/ui/OrganicButton';
import { OrganicIcon } from '@/components/ui/OrganicIcon';
import { Modal } from '@/components/ui/Modal';
import { Input } from '@/components/ui/Input';
import { confirm } from '@/utils/feedback';
import { canManagePassword } from '@/domain/auth/loginModes';
import './index.scss';

export default function Profile() {
  const { user, setUser, logout } = useAuthStore();
  const [showNicknameModal, setShowNicknameModal] = useState(false);
  const [nickname, setNickname] = useState('');
  const [isSaving, setIsSaving] = useState(false);
  const [showAboutModal, setShowAboutModal] = useState(false);

  const displayName = useMemo(() => {
    const name = user?.name?.trim();
    return name && name.length > 0 ? name : '未设置昵称';
  }, [user?.name]);

  const phoneText = useMemo(() => {
    if (!user?.phone) return '未绑定手机号';
    if (user.phone.length < 7) return user.phone;
    return `${user.phone.slice(0, 3)}****${user.phone.slice(-4)}`;
  }, [user?.phone]);

  const avatarLetter = useMemo(() => {
    const name = user?.name?.trim();
    return name && name.length > 0 ? name[0].toUpperCase() : '';
  }, [user?.name]);

  const handleOpenNicknameEdit = () => {
    setNickname(user?.name || '');
    setShowNicknameModal(true);
  };

  const handleSaveNickname = async () => {
    const nextName = nickname.trim();
    if (!nextName) return;
    if (!user) return;

    setIsSaving(true);
    try {
      const response = await updateProfile(nextName);
      setUser({ ...user, ...response.data.user });
      setShowNicknameModal(false);
    } catch {
      // 静默处理错误，用户可重试
    } finally {
      setIsSaving(false);
    }
  };

  const handleLogout = async () => {
    const confirmed = await confirm('确定要退出当前账号吗？', '退出登录');
    if (!confirmed) return;
    await logout();
    Taro.reLaunch({ url: '/pages/login/index' });
  };

  const handleChangePassword = () => {
    Taro.navigateTo({ url: '/pages/set-password/index' });
  };

  const handleAbout = () => {
    setShowAboutModal(true);
  };

  return (
    <OrganicBackground variant="morning">
      <View className="page-profile">
        <OrganicCard shadow>
          <View className="profile-top">
            <View className="avatar-wrap">
              {avatarLetter ? (
                <Text className="avatar-text">{avatarLetter}</Text>
              ) : (
                <OrganicIcon name="user" size={28} color="#FFFFFF" />
              )}
            </View>
            <View className="profile-text">
              <View
                className="nickname-row"
                hoverClass="nickname-row--pressed"
                onClick={handleOpenNicknameEdit}
              >
                <Text className="nickname">{displayName}</Text>
                <View className="edit-pill">
                  <OrganicIcon name="edit" size={12} color="#C96453" />
                  <Text className="edit-pill-text">编辑</Text>
                </View>
              </View>
              <Text className="phone">{phoneText}</Text>
            </View>
          </View>
        </OrganicCard>

        <OrganicCard shadow>
          {canManagePassword(user) && (
            <View
              className="menu-item"
              hoverClass="menu-item--pressed"
              onClick={handleChangePassword}
            >
              <View className="menu-left">
                <View className="menu-icon">
                  <OrganicIcon name="lock" size={16} color="#D96B58" />
                </View>
                <Text className="menu-text">修改密码</Text>
              </View>
              <Text className="menu-arrow">›</Text>
            </View>
          )}
          {user?.role === 'admin' && (
            <View
              className="menu-item"
              hoverClass="menu-item--pressed"
              onClick={() => Taro.navigateTo({ url: '/pages/admin-content/index' })}
            >
              <View className="menu-left">
                <View className="menu-icon menu-icon--mint">
                  <OrganicIcon name="book" size={16} color="#4E9466" />
                </View>
                <Text className="menu-text">内容管理</Text>
              </View>
              <Text className="menu-arrow">›</Text>
            </View>
          )}
          <View
            className="menu-item"
            hoverClass="menu-item--pressed"
            onClick={() => Taro.navigateTo({ url: '/pages/terms/index' })}
          >
            <View className="menu-left">
              <View className="menu-icon menu-icon--peach">
                <OrganicIcon name="doc" size={16} color="#CF8246" />
              </View>
              <Text className="menu-text">用户服务协议</Text>
            </View>
            <Text className="menu-arrow">›</Text>
          </View>
          <View
            className="menu-item"
            hoverClass="menu-item--pressed"
            onClick={() => Taro.navigateTo({ url: '/pages/privacy/index' })}
          >
            <View className="menu-left">
              <View className="menu-icon menu-icon--sky">
                <OrganicIcon name="shield" size={16} color="#4B89A6" />
              </View>
              <Text className="menu-text">隐私政策</Text>
            </View>
            <Text className="menu-arrow">›</Text>
          </View>
          <View
            className="menu-item"
            hoverClass="menu-item--pressed"
            onClick={handleAbout}
          >
            <View className="menu-left">
              <View className="menu-icon">
                <OrganicIcon name="info" size={16} color="#D96B58" />
              </View>
              <Text className="menu-text">关于我们</Text>
            </View>
            <Text className="menu-arrow">›</Text>
          </View>
          <View
            className="menu-item"
            hoverClass="menu-item--pressed"
            onClick={handleLogout}
          >
            <View className="menu-left">
              <View className="menu-icon menu-icon--danger">
                <OrganicIcon name="logout" size={16} color="#D64545" />
              </View>
              <Text className="menu-text menu-text--danger">退出登录</Text>
            </View>
            <Text className="menu-arrow">›</Text>
          </View>
        </OrganicCard>
      </View>

      <Modal
        visible={showNicknameModal}
        onClose={() => setShowNicknameModal(false)}
        title="修改昵称"
      >
        <View className="edit-modal-content">
          <View className="edit-modal-input">
            <Input
              value={nickname}
              onInput={(e: { detail: { value: string } }) => setNickname(e.detail.value)}
              placeholder="请输入您的昵称"
              maxlength={20}
            />
          </View>
          <OrganicButton
            title={isSaving ? '保存中...' : '保存'}
            onPress={handleSaveNickname}
            loading={isSaving}
            disabled={isSaving}
          />
        </View>
      </Modal>

      <Modal
        visible={showAboutModal}
        onClose={() => setShowAboutModal(false)}
        title="关于我们"
      >
        <View className="about-modal-content">
          <View className="about-logo">
            <OrganicIcon name="sprout" size={30} color="#D96B58" />
          </View>
          <Text className="about-name">萌芽护航</Text>
          <Text className="about-version">版本 1.0.0</Text>
          <Text className="about-desc">
            萌芽护航是一款专为新生儿及早产儿家庭设计的健康管理应用，提供成长记录、健康监测、喂养管理等功能，助力宝宝健康成长。
          </Text>
        </View>
      </Modal>
    </OrganicBackground>
  );
}
