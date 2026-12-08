import React from 'react';
import { View, Text } from '@tarojs/components';
import { OrganicIcon, type OrganicIconName } from '@/components/ui/OrganicIcon';
import './ActionGrid.scss';

export interface ActionItem {
  id: string;
  title: string;
  icon?: string;
  iconName?: OrganicIconName;
  iconColor?: string;
  tint?: string;
  onClick?: () => void;
}

interface ActionGridProps {
  items: ActionItem[];
}

export const ActionGrid: React.FC<ActionGridProps> = ({ items }) => {
  const count = items.length;
  const gridModifier =
    count === 5
      ? 'action-grid--bento5'
      : count === 3
        ? 'action-grid--cols3'
        : 'action-grid--cols4';

  return (
    <View className={`action-grid ${gridModifier}`}>
      {items.map((item, idx) => {
        const isWide = count === 5 && idx < 2;
        return (
          <View
            key={item.id}
            className={`action-grid__item${isWide ? ' action-grid__item--wide' : ''}`}
            style={{ backgroundColor: item.tint ?? '#FFF0EC' }}
            onClick={item.onClick}
            hoverClass="action-grid__item--pressed"
          >
            <View className="action-grid__icon-wrap">
              {item.iconName ? (
                <OrganicIcon
                  name={item.iconName}
                  size={20}
                  color={item.iconColor ?? '#D96B58'}
                />
              ) : (
                <Text className="action-grid__icon">{item.icon}</Text>
              )}
            </View>
            <Text className="action-grid__title">{item.title}</Text>
          </View>
        );
      })}
    </View>
  );
};
