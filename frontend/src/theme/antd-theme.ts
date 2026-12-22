import type { ThemeConfig } from 'antd'

import {
  colors,
  fontSizes,
  layout,
  radii,
  typography,
} from './tokens'

export const antdTheme: ThemeConfig = {
  token: {
    colorPrimary: colors.primary,
    colorPrimaryHover: colors.primaryHover,
    colorLink: colors.primary,
    colorInfo: colors.primary,
    colorSuccess: colors.success,
    colorWarning: colors.warning,
    colorError: colors.danger,
    colorBgLayout: colors.background,
    colorBgContainer: colors.background,
    colorBgTextHover: colors.backgroundHover,
    colorBgTextActive: colors.backgroundHover,
    colorBorder: colors.border,
    colorBorderSecondary: colors.border,
    colorSplit: colors.border,
    colorText: colors.textPrimary,
    colorTextSecondary: colors.textSecondary,
    colorTextDisabled: colors.textDisabled,
    fontFamily: typography.fontFamily,
    fontSize: fontSizes.base,
    borderRadius: radii.md,
    borderRadiusSM: radii.sm,
    borderRadiusLG: radii.lg,
    controlHeight: layout.controlHeight,
    controlHeightSM: layout.compactControlHeight,
    motionDurationMid: '0.14s',
    boxShadow: 'none',
    boxShadowSecondary: 'none',
  },
  components: {
    Button: {
      borderRadius: radii.md,
      fontWeight: 500,
      primaryShadow: 'none',
      defaultShadow: 'none',
      dangerShadow: 'none',
    },
    Input: {
      activeShadow: 'none',
    },
    Select: {
      optionSelectedBg: colors.primaryLight,
    },
    Tabs: {
      inkBarColor: colors.primary,
      itemSelectedColor: colors.primary,
      itemHoverColor: colors.primaryHover,
      titleFontSize: fontSizes.md,
    },
    Table: {
      headerBg: colors.backgroundSecondary,
      headerColor: colors.textSecondary,
      rowHoverBg: colors.backgroundHover,
      borderColor: colors.border,
      headerSplitColor: 'transparent',
    },
    Dropdown: {
      controlItemBgHover: colors.backgroundHover,
      controlItemBgActive: colors.primaryLight,
    },
    Tooltip: {
      colorBgSpotlight: colors.textPrimary,
    },
  },
}
