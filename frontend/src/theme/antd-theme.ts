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
    colorBgLayout: colors.backgroundSecondary,
    colorBgContainer: colors.background,
    colorBgTextHover: colors.backgroundHover,
    colorBgTextActive: colors.backgroundHover,
    colorBorder: colors.borderStrong,
    colorBorderSecondary: colors.border,
    colorSplit: colors.border,
    colorText: colors.textPrimary,
    colorTextSecondary: colors.textSecondary,
    colorTextDisabled: colors.textDisabled,
    colorTextPlaceholder: colors.textPlaceholder,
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
      controlHeight: layout.compactControlHeight,
      activeShadow: 'none',
    },
    Select: {
      controlHeight: layout.compactControlHeight,
      optionSelectedBg: colors.primaryLight,
    },
    Table: {
      headerBg: colors.backgroundSecondary,
      headerColor: colors.textSecondary,
      rowHoverBg: colors.backgroundHover,
      borderColor: colors.border,
      headerSplitColor: 'transparent',
    },
    Dropdown: {
      colorBgElevated: colors.background,
      boxShadowSecondary: `0 0 0 1px ${colors.border}, 0 8px 28px rgb(24 45 50 / 12%)`,
      controlItemBgHover: colors.primaryLight,
      controlItemBgActive: colors.primaryLight,
    },
    Tooltip: {
      colorBgSpotlight: colors.textPrimary,
    },
  },
}
