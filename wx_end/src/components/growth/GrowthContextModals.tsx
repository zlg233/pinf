import React, { useEffect, useState } from 'react';
import { Input, Text, View } from '@tarojs/components';
import Taro from '@tarojs/taro';
import { Modal } from '@/components/ui/Modal';
import {
  createDevelopmentAssessment,
  upsertFeedingLog,
} from '@/services/api/growth';
import type { FeedingType } from '@/types/growth';
import './GrowthContextModals.scss';

function todayIsoDate(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

// ────────────────────────────── 今日喂养日记弹窗 ──────────────────────────────

interface FeedingLogModalProps {
  visible: boolean;
  babyId: number;
  onClose: () => void;
  onSaved: () => void;
}

const FEED_TYPE_OPTIONS: Array<{ value: FeedingType; label: string }> = [
  { value: 'breast', label: '纯母乳' },
  { value: 'formula', label: '配方奶' },
  { value: 'mixed', label: '混合喂养' },
];

export const FeedingLogModal: React.FC<FeedingLogModalProps> = ({
  visible,
  babyId,
  onClose,
  onSaved,
}) => {
  const [recordDate, setRecordDate] = useState(todayIsoDate);
  const [feedType, setFeedType] = useState<FeedingType>('mixed');
  const [totalVolumeMl, setTotalVolumeMl] = useState('');
  const [vomitingCount, setVomitingCount] = useState('0');
  const [refusal, setRefusal] = useState(false);
  const [choking, setChoking] = useState(false);
  const [poorFeeding, setPoorFeeding] = useState(false);
  const [note, setNote] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (visible) {
      setRecordDate(todayIsoDate());
    }
  }, [visible]);

  const handleSubmit = async () => {
    if (submitting) return;
    const vol = totalVolumeMl.trim() ? Number(totalVolumeMl.trim()) : undefined;
    if (vol !== undefined && (Number.isNaN(vol) || vol < 0)) {
      Taro.showToast({ title: '请输入有效的奶量数值', icon: 'none' });
      return;
    }
    const vomit = vomitingCount.trim() ? Math.max(0, Math.round(Number(vomitingCount.trim()) || 0)) : 0;

    setSubmitting(true);
    try {
      await upsertFeedingLog(babyId, {
        recordDate,
        feedType,
        totalVolumeMl: vol,
        vomitingCount: vomit,
        refusal,
        choking,
        poorFeeding,
        note: note.trim() || undefined,
      });
      Taro.showToast({ title: '已更新喂养日记', icon: 'success' });
      onSaved();
      onClose();
    } catch (err) {
      const msg = err instanceof Error ? err.message : '保存失败，请稍后重试';
      Taro.showToast({ title: msg, icon: 'none' });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal visible={visible} onClose={onClose} title="记今日喂养日记">
      <View className="growth-ctx-modal">
        <View className="growth-ctx-modal__field">
          <Text className="growth-ctx-modal__label">记录日期（同日提交将自动覆盖更新）</Text>
          <Input
            className="growth-ctx-modal__input"
            value={recordDate}
            onInput={(e) => setRecordDate(e.detail.value)}
            placeholder="YYYY-MM-DD"
          />
        </View>

        <View className="growth-ctx-modal__field">
          <Text className="growth-ctx-modal__label">喂养方式</Text>
          <View className="growth-ctx-modal__chips">
            {FEED_TYPE_OPTIONS.map((opt) => (
              <View
                key={opt.value}
                className={`growth-ctx-modal__chip${feedType === opt.value ? ' growth-ctx-modal__chip--active' : ''}`}
                onClick={() => setFeedType(opt.value)}
              >
                <Text
                  className={`growth-ctx-modal__chip-text${feedType === opt.value ? ' growth-ctx-modal__chip-text--active' : ''}`}
                >
                  {opt.label}
                </Text>
              </View>
            ))}
          </View>
        </View>

        <View className="growth-ctx-modal__row">
          <View className="growth-ctx-modal__half">
            <Text className="growth-ctx-modal__label">当日总奶量 (ml)</Text>
            <Input
              className="growth-ctx-modal__input"
              type="digit"
              value={totalVolumeMl}
              onInput={(e) => setTotalVolumeMl(e.detail.value)}
              placeholder="如 620（选填）"
            />
          </View>
          <View className="growth-ctx-modal__half">
            <Text className="growth-ctx-modal__label">呕吐次数</Text>
            <Input
              className="growth-ctx-modal__input"
              type="number"
              value={vomitingCount}
              onInput={(e) => setVomitingCount(e.detail.value)}
              placeholder="0"
            />
          </View>
        </View>

        <View className="growth-ctx-modal__field">
          <Text className="growth-ctx-modal__label">喂养异常信号（多选）</Text>
          <View className="growth-ctx-modal__chips">
            <View
              className={`growth-ctx-modal__chip${refusal ? ' growth-ctx-modal__chip--warn' : ''}`}
              onClick={() => setRefusal((v) => !v)}
            >
              <Text
                className={`growth-ctx-modal__chip-text${refusal ? ' growth-ctx-modal__chip-text--warn' : ''}`}
              >
                拒奶
              </Text>
            </View>
            <View
              className={`growth-ctx-modal__chip${choking ? ' growth-ctx-modal__chip--warn' : ''}`}
              onClick={() => setChoking((v) => !v)}
            >
              <Text
                className={`growth-ctx-modal__chip-text${choking ? ' growth-ctx-modal__chip-text--warn' : ''}`}
              >
                呛奶
              </Text>
            </View>
            <View
              className={`growth-ctx-modal__chip${poorFeeding ? ' growth-ctx-modal__chip--warn' : ''}`}
              onClick={() => setPoorFeeding((v) => !v)}
            >
              <Text
                className={`growth-ctx-modal__chip-text${poorFeeding ? ' growth-ctx-modal__chip-text--warn' : ''}`}
              >
                喂养困难
              </Text>
            </View>
          </View>
        </View>

        <View className="growth-ctx-modal__field">
          <Text className="growth-ctx-modal__label">备注（选填）</Text>
          <Input
            className="growth-ctx-modal__input"
            value={note}
            onInput={(e) => setNote(e.detail.value)}
            placeholder="例如：下午奶嘴换慢流速后有所好转"
          />
        </View>

        <View className="growth-ctx-modal__actions">
          <View className="growth-ctx-modal__btn-cancel" onClick={onClose}>
            <Text className="growth-ctx-modal__btn-cancel-text">取消</Text>
          </View>
          <View
            className="growth-ctx-modal__btn-submit"
            onClick={handleSubmit}
          >
            <Text className="growth-ctx-modal__btn-submit-text">
              {submitting ? '保存中...' : '保存并刷新风险'}
            </Text>
          </View>
        </View>
      </View>
    </Modal>
  );
};

// ────────────────────────────── 发育评估记录弹窗 ──────────────────────────────

interface DevelopmentModalProps {
  visible: boolean;
  babyId: number;
  onClose: () => void;
  onSaved: () => void;
}

export const DevelopmentModal: React.FC<DevelopmentModalProps> = ({
  visible,
  babyId,
  onClose,
  onSaved,
}) => {
  const [motorDelay, setMotorDelay] = useState(false);
  const [fineMotorDelay, setFineMotorDelay] = useState(false);
  const [languageDelay, setLanguageDelay] = useState(false);
  const [socialDelay, setSocialDelay] = useState(false);
  const [abnormalSigns, setAbnormalSigns] = useState(false);
  const [assessedBy, setAssessedBy] = useState('家长自评');
  const [note, setNote] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const toggleItems: Array<{ label: string; active: boolean; toggle: () => void }> = [
    { label: '大运动偏离', active: motorDelay, toggle: () => setMotorDelay((v) => !v) },
    { label: '精细运动偏离', active: fineMotorDelay, toggle: () => setFineMotorDelay((v) => !v) },
    { label: '语言发育偏离', active: languageDelay, toggle: () => setLanguageDelay((v) => !v) },
    { label: '社交互动偏离', active: socialDelay, toggle: () => setSocialDelay((v) => !v) },
    { label: '异常症状（呼吸/发绀/精神差）', active: abnormalSigns, toggle: () => setAbnormalSigns((v) => !v) },
  ];

  const handleSubmit = async () => {
    if (submitting) return;
    setSubmitting(true);
    try {
      await createDevelopmentAssessment(babyId, {
        motorDelay,
        fineMotorDelay,
        languageDelay,
        socialDelay,
        abnormalSigns,
        assessedBy: assessedBy.trim() || '家长自评',
        note: note.trim() || undefined,
      });
      Taro.showToast({ title: '已记录发育评估', icon: 'success' });
      onSaved();
      onClose();
    } catch (err) {
      const msg = err instanceof Error ? err.message : '保存失败，请稍后重试';
      Taro.showToast({ title: msg, icon: 'none' });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal visible={visible} onClose={onClose} title="记录发育评估信号">
      <View className="growth-ctx-modal">
        <View className="growth-ctx-modal__field">
          <Text className="growth-ctx-modal__label">
            若以下各项均正常，直接保存即可；存在异常/门诊提示请点选对应项：
          </Text>
          <View className="growth-ctx-modal__chips">
            {toggleItems.map((item) => (
              <View
                key={item.label}
                className={`growth-ctx-modal__chip${item.active ? ' growth-ctx-modal__chip--warn' : ''}`}
                onClick={item.toggle}
              >
                <Text
                  className={`growth-ctx-modal__chip-text${item.active ? ' growth-ctx-modal__chip-text--warn' : ''}`}
                >
                  {item.label}
                </Text>
              </View>
            ))}
          </View>
        </View>

        <View className="growth-ctx-modal__field">
          <Text className="growth-ctx-modal__label">评估来源</Text>
          <Input
            className="growth-ctx-modal__input"
            value={assessedBy}
            onInput={(e) => setAssessedBy(e.detail.value)}
            placeholder="例如：儿保门诊 / 家长自评"
          />
        </View>

        <View className="growth-ctx-modal__field">
          <Text className="growth-ctx-modal__label">备注（选填）</Text>
          <Input
            className="growth-ctx-modal__input"
            value={note}
            onInput={(e) => setNote(e.detail.value)}
            placeholder="可补充门诊量表结论或居家观察"
          />
        </View>

        <View className="growth-ctx-modal__actions">
          <View className="growth-ctx-modal__btn-cancel" onClick={onClose}>
            <Text className="growth-ctx-modal__btn-cancel-text">取消</Text>
          </View>
          <View className="growth-ctx-modal__btn-submit" onClick={handleSubmit}>
            <Text className="growth-ctx-modal__btn-submit-text">
              {submitting ? '保存中...' : '保存并刷新风险'}
            </Text>
          </View>
        </View>
      </View>
    </Modal>
  );
};
