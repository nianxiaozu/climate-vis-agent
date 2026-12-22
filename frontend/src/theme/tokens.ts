export const colors = {
  primary: '#6864D9',
  primaryHover: '#5652C4',
  primaryLight: '#E9E8FF',
  background: '#FFFFFF',
  backgroundSecondary: '#F7F8FA',
  backgroundHover: '#F1F2F6',
  border: '#E8EAF0',
  borderStrong: '#D9DCE5',
  textPrimary: '#242633',
  textSecondary: '#72788A',
  textDisabled: '#A6AAB5',
  success: '#16A078',
  warning: '#D99A32',
  danger: '#D95757',
} as const

export const spacing = {
  0: 0,
  1: 4,
  2: 8,
  3: 12,
  4: 16,
  5: 20,
  6: 24,
  8: 32,
  10: 40,
} as const

export const fontSizes = {
  xs: 11,
  sm: 12,
  md: 13,
  base: 14,
  lg: 16,
  xl: 18,
  pageTitle: 22,
} as const

export const radii = {
  sm: 4,
  md: 6,
  lg: 8,
} as const

export const layout = {
  headerHeight: 48,
  toolbarHeight: 44,
  sidebarWidth: 240,
  sidebarCollapsedWidth: 48,
  controlHeight: 32,
  compactControlHeight: 28,
  pagePadding: 20,
  contentGap: 16,
} as const

export const typography = {
  fontFamily:
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  monoFontFamily:
    "'SFMono-Regular', 'Cascadia Code', 'JetBrains Mono', Consolas, monospace",
} as const

export const motion = {
  fast: 140,
} as const

export const chart = {
  background: colors.background,
  grid: colors.border,
  axis: colors.borderStrong,
  label: colors.textSecondary,
  palette: [
    colors.primary,
    '#2F8F9D',
    colors.warning,
    '#4A7C59',
    colors.danger,
  ],
} as const

export const tokens = {
  colors,
  spacing,
  fontSizes,
  radii,
  layout,
  typography,
  motion,
  chart,
} as const
